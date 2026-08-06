import configparser
import math
import sys
import time
from pathlib import Path

import cv2
from ultralytics import YOLO

from tracker import Track

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config" / "config.ini"
MODEL_PATH = BASE_DIR / "models" / "yolov8s.pt"

# Suitcase + handbag are usually left on the ground. Backpack is usually worn.
GROUND_BAG_CLASS_IDS = {26, 28}
ALL_BAG_CLASS_IDS = {24, 26, 28}
PERSON_CLASS_ID = 0
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".m4v", ".webm"}


def load_config():
    parser = configparser.ConfigParser()
    parser.read(CONFIG_PATH)
    defaults = parser["DEFAULT"]
    bag_classes = defaults.get("bag_classes", fallback="26,28")
    bag_class_ids = {int(value.strip()) for value in bag_classes.split(",") if value.strip()}
    return {
        "show_gui": defaults.getboolean("show_gui", fallback=True),
        "save_output_video": defaults.getboolean("save_output_video", fallback=True),
        "distance_threshold": defaults.getint("distance_from_bag", fallback=100),
        "unattended_time_sec": defaults.getfloat("unattended_time_sec", fallback=1.5),
        "process_every_n_frames": defaults.getint("process_every_n_frames", fallback=1),
        "output_dir": BASE_DIR / defaults.get("output_dir", fallback="output"),
        "bag_class_ids": bag_class_ids or GROUND_BAG_CLASS_IDS,
    }


def select_video_file():
    """Open a native file picker, with a terminal fallback."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        file_path = filedialog.askopenfilename(
            title="Select a video file",
            initialdir=str(Path.home() / "Videos"),
            filetypes=[
                ("Video files", "*.mp4 *.avi *.mov *.mkv *.wmv *.m4v *.webm"),
                ("All files", "*.*"),
            ],
        )
        root.destroy()
        if file_path:
            return Path(file_path)
    except Exception as exc:
        print(f"File picker unavailable ({exc}). Enter the path manually.")

    while True:
        manual_path = input("Enter full path to your video file: ").strip().strip('"')
        if not manual_path:
            print("No path entered. Try again or press Ctrl+C to exit.")
            continue

        path = Path(manual_path)
        if path.is_file():
            return path

        print(f"File not found: {path}")


def validate_video_path(path: Path):
    if not path.is_file():
        print(f"Error: Video file not found: {path}")
        sys.exit(1)

    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        print(f"Warning: '{path.suffix}' may not be a supported video format.")

    return path


def box_iou(box1, box2):
    x1 = max(box1[0], box2[0])
    y1 = max(box1[1], box2[1])
    x2 = min(box1[2], box2[2])
    y2 = min(box1[3], box2[3])

    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    if intersection == 0:
        return 0.0

    area1 = (box1[2] - box1[0]) * (box1[3] - box1[1])
    area2 = (box2[2] - box2[0]) * (box2[3] - box2[1])
    union = area1 + area2 - intersection
    return intersection / union if union > 0 else 0.0


def is_bag_carried_by_person(bag_bbox, person_bbox):
    if box_iou(bag_bbox, person_bbox) > 0.12:
        return True

    bag_cx = (bag_bbox[0] + bag_bbox[2]) / 2
    bag_cy = (bag_bbox[1] + bag_bbox[3]) / 2
    px1, py1, px2, py2 = person_bbox
    return px1 <= bag_cx <= px2 and py1 <= bag_cy <= py2


def person_to_bag_distance(person_box, bag_box):
    """Distance from a person's feet to the bag center."""
    foot_x = (person_box[0] + person_box[2]) / 2
    foot_y = person_box[3]
    bag_x = (bag_box[0] + bag_box[2]) / 2
    bag_y = (bag_box[1] + bag_box[3]) / 2
    return math.hypot(bag_x - foot_x, bag_y - foot_y)


def scaled_distance_threshold(frame_width, frame_height, base_threshold):
    frame_scale = min(frame_width, frame_height) / 1080.0
    return max(50, int(base_threshold * max(frame_scale, 0.45)))


def find_attending_person(bag_bbox, person_tracks, distance_threshold):
    nearest_person = None
    nearest_distance = float("inf")

    for person_box in person_tracks:
        if is_bag_carried_by_person(bag_bbox, person_box.bbox):
            return person_box, 0.0

        distance = person_to_bag_distance(person_box.bbox, bag_bbox)
        if distance <= distance_threshold and distance < nearest_distance:
            nearest_distance = distance
            nearest_person = person_box

    if nearest_person is None:
        return None, nearest_distance

    return nearest_person, nearest_distance


def evaluate_bag_status(
    bag_track,
    person_tracks,
    bag_separation_frames,
    distance_threshold,
    unattended_frame_limit,
):
    bag_id = bag_track.track_id
    bag_bbox = bag_track.bbox

    for person_box in person_tracks:
        if is_bag_carried_by_person(bag_bbox, person_box.bbox):
            bag_separation_frames[bag_id] = 0
            return {
                "label": "Carried",
                "color": (0, 180, 255),
                "is_unattended": False,
                "nearest_person": person_box,
                "distance": 0.0,
                "separated_frames": 0,
            }

    nearest_person, nearest_distance = find_attending_person(
        bag_bbox,
        person_tracks,
        distance_threshold,
    )

    if nearest_person is not None:
        bag_separation_frames[bag_id] = 0
        return {
            "label": "Attended",
            "color": (0, 200, 0),
            "is_unattended": False,
            "nearest_person": nearest_person,
            "distance": nearest_distance,
            "separated_frames": 0,
        }

    separated_frames = bag_separation_frames.get(bag_id, 0) + 1
    bag_separation_frames[bag_id] = separated_frames
    separated_seconds = separated_frames / max(unattended_frame_limit, 1) * (
        unattended_frame_limit / max(unattended_frame_limit, 1)
    )

    is_unattended = separated_frames >= unattended_frame_limit
    if is_unattended:
        label = "ABANDONED"
        color = (0, 0, 255)
    else:
        label = "Unattended"
        color = (0, 140, 255)

    return {
        "label": label,
        "color": color,
        "is_unattended": is_unattended,
        "nearest_person": None,
        "distance": nearest_distance,
        "separated_frames": separated_frames,
        "separated_seconds": separated_seconds,
    }


def draw_bag_annotation(frame, bag_bbox, status, distance_threshold):
    left, top, right, bottom = map(int, bag_bbox)
    color = status["color"]
    thickness = 4 if status["is_unattended"] else 2

    cv2.rectangle(frame, (left, top), (right, bottom), color, thickness)
    cv2.putText(
        frame,
        status["label"],
        (max(left, 0), max(top - 12, 20)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.85,
        color,
        2,
    )

    if status["nearest_person"] is not None:
        distance_text = f"{status['distance']:.0f}px from person #{status['nearest_person'].track_id}"
    else:
        distance_text = f"no person within {distance_threshold}px"

    if status["separated_frames"] > 0:
        distance_text += f" | alone {status['separated_frames']}f"

    cv2.putText(
        frame,
        distance_text,
        (max(left, 0), min(bottom + 22, frame.shape[0] - 10)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        color,
        2,
    )

    nearest_person = status.get("nearest_person")
    if nearest_person is not None:
        owner_center = (
            int((nearest_person.bbox[0] + nearest_person.bbox[2]) / 2),
            int(nearest_person.bbox[3]),
        )
        bag_center = (int((left + right) / 2), int((top + bottom) / 2))
        cv2.line(frame, owner_center, bag_center, color, 2)


def draw_alert_banner(frame, abandoned_count, unattended_count):
    if abandoned_count <= 0 and unattended_count <= 0:
        return

    if abandoned_count > 0:
        banner = f"ALERT: {abandoned_count} ABANDONED BAG(S)"
        bg_color = (0, 0, 180)
    else:
        banner = f"WARNING: {unattended_count} UNATTENDED BAG(S)"
        bg_color = (0, 120, 220)

    cv2.rectangle(frame, (0, 0), (frame.shape[1], 48), bg_color, -1)
    cv2.putText(
        frame,
        banner,
        (16, 32),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (255, 255, 255),
        2,
    )


def split_tracks(results, bag_class_ids):
    person_tracks = []
    bag_tracks = []

    for result in results:
        if result.boxes is None or result.boxes.id is None:
            continue

        for box in result.boxes:
            class_id = int(box.cls[0])
            track_id = int(box.id[0])
            bbox = box.xyxy[0].tolist()
            track = Track(track_id, bbox)

            if class_id == PERSON_CLASS_ID:
                person_tracks.append(track)
            elif class_id in bag_class_ids:
                bag_tracks.append(track)

    return person_tracks, bag_tracks


def load_model():
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model_file = str(MODEL_PATH) if MODEL_PATH.exists() else "yolov8s.pt"
    print(f"Loading YOLO model: {model_file}")
    return YOLO(model_file)


def build_output_path(video_path: Path, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = output_dir / f"{video_path.stem}_labeled.mp4"
    if not candidate.exists():
        return candidate

    index = 1
    while True:
        candidate = output_dir / f"{video_path.stem}_labeled_{index}.mp4"
        if not candidate.exists():
            return candidate
        index += 1


def create_video_writer(output_path: Path, width: int, height: int, fps: float):
    writer_fps = fps if fps > 0 else 25.0
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(output_path), fourcc, writer_fps, (width, height))
    if not writer.isOpened():
        print(f"Error: Could not create output video: {output_path}")
        sys.exit(1)
    return writer


def run_detection(video_path: Path, config):
    model = load_model()
    cap = cv2.VideoCapture(str(video_path))

    if not cap.isOpened():
        print(f"Error: Could not open video: {video_path}")
        sys.exit(1)

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frame_total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"\nProcessing: {video_path.name}")
    print(f"Resolution: {frame_width}x{frame_height}")
    print(f"FPS: {fps:.2f}")
    if frame_total:
        print(f"Frames: {frame_total}")
    print("Press 'q' in the video window to stop early.\n")

    bag_separation_frames = {}
    frame_count = 0
    yolo_times = []
    video_writer = None
    output_path = None
    abandoned_alert_ids = set()

    show_gui = config["show_gui"]
    save_output_video = config["save_output_video"]
    bag_class_ids = config["bag_class_ids"]
    distance_threshold = scaled_distance_threshold(
        frame_width,
        frame_height,
        config["distance_threshold"],
    )
    unattended_frame_limit = max(1, int(config["unattended_time_sec"] * fps))
    process_every_n = max(1, config["process_every_n_frames"])

    print(f"Monitoring bag classes: {sorted(bag_class_ids)}")
    print(f"Distance threshold: {distance_threshold}px")
    print(f"Abandoned after: {config['unattended_time_sec']:.1f}s ({unattended_frame_limit} frames)\n")

    if save_output_video:
        output_path = build_output_path(video_path, config["output_dir"])
        video_writer = create_video_writer(output_path, frame_width, frame_height, fps)
        print(f"Saving labeled video to: {output_path}\n")

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                print("\nFinished processing video.")
                break

            frame_count += 1
            if frame_count % process_every_n != 0:
                if video_writer is not None:
                    video_writer.write(frame)
                if show_gui:
                    cv2.imshow("Unattended Baggage Detection", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
                continue

            yolo_start = time.time()
            results = model.track(
                frame,
                persist=True,
                tracker="bytetrack.yaml",
                classes=[PERSON_CLASS_ID, *bag_class_ids],
                verbose=False,
            )
            yolo_times.append(time.time() - yolo_start)

            person_tracks, bag_tracks = split_tracks(results, bag_class_ids)
            abandoned_count = 0
            unattended_count = 0

            if frame_count == 1 or frame_count % 30 == 0:
                print(
                    f"[frame {frame_count}] persons={len(person_tracks)} "
                    f"bags={len(bag_tracks)}"
                )

            for bag_box in bag_tracks:
                status = evaluate_bag_status(
                    bag_box,
                    person_tracks,
                    bag_separation_frames,
                    distance_threshold,
                    unattended_frame_limit,
                )
                draw_bag_annotation(frame, bag_box.bbox, status, distance_threshold)

                if status["label"] == "Unattended":
                    unattended_count += 1
                if status["is_unattended"]:
                    abandoned_count += 1
                    if bag_box.track_id not in abandoned_alert_ids:
                        abandoned_alert_ids.add(bag_box.track_id)
                        print(
                            f"ALERT: Bag #{bag_box.track_id} ABANDONED "
                            f"after {status['separated_frames']} frames alone"
                        )

                if frame_count % 30 == 0:
                    print(
                        f"  bag #{bag_box.track_id}: {status['label']} "
                        f"(nearest={status['distance']:.0f}px, "
                        f"alone={status['separated_frames']}f)"
                    )

            for person_box in person_tracks:
                left, top, right, bottom = map(int, person_box.bbox)
                cv2.rectangle(frame, (left, top), (right, bottom), (255, 180, 0), 2)
                cv2.putText(
                    frame,
                    f"Person #{person_box.track_id}",
                    (max(left, 0), max(top - 10, 0)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    (255, 180, 0),
                    2,
                )

            draw_alert_banner(frame, abandoned_count, unattended_count)

            if show_gui:
                display = cv2.resize(frame, (960, 540))
                cv2.imshow("Unattended Baggage Detection", display)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    print("\nStopped by user.")
                    break

            if video_writer is not None:
                video_writer.write(frame)

    except KeyboardInterrupt:
        print("\nProcess interrupted by user.")
    finally:
        cap.release()
        if video_writer is not None:
            video_writer.release()
        cv2.destroyAllWindows()

        if output_path is not None:
            print(f"\nLabeled video saved to: {output_path.resolve()}")

        if yolo_times:
            avg_time = sum(yolo_times) / len(yolo_times)
            print(f"\nProcessed {len(yolo_times)} frame(s) with inference.")
            print(f"Average inference time per frame: {avg_time:.4f} seconds")


def main():
    print("=" * 50)
    print("  Unattended Baggage Detection")
    print("=" * 50)
    print("\nSelect a video file from your computer...")

    config = load_config()
    video_path = validate_video_path(select_video_file())
    run_detection(video_path, config)


if __name__ == "__main__":
    main()
