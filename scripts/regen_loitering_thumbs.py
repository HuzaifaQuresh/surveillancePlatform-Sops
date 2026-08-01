"""Regenerate loitering/intrusion review thumbnails with bbox overlays.

Runs inside the Frigate container:
  python3 /tmp/regen_loitering_thumbs.py
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import cv2
import numpy as np
import requests

CLIPS = Path("/media/frigate/clips/review")
DB_CANDIDATES = [
    "/config/frigate.db",
    "/media/frigate/frigate.db",
    "/data/frigate.db",
]
API = "http://127.0.0.1:5001"
THUMB_HEIGHT = 180


def find_db() -> str:
    for p in DB_CANDIDATES:
        if os.path.exists(p):
            return p
    raise SystemExit("frigate.db not found")


def draw_box(frame, box, label, color):
    x1, y1, x2, y2 = [int(v) for v in box]
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 3)
    text = label
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.6
    thickness = 2
    (tw, th), _ = cv2.getTextSize(text, font, scale, thickness)
    y_text = max(0, y1 - 8)
    cv2.rectangle(frame, (x1, y_text - th - 6), (x1 + tw + 8, y_text + 4), color, -1)
    cv2.putText(frame, text, (x1 + 4, y_text), font, scale, (0, 0, 0), thickness, cv2.LINE_AA)


def banner(frame, text, color):
    h, w = frame.shape[:2]
    bh = max(28, h // 12)
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w, bh), color, -1)
    cv2.addWeighted(overlay, 0.8, frame, 0.2, 0, frame)
    cv2.putText(
        frame,
        text,
        (10, int(bh * 0.72)),
        cv2.FONT_HERSHEY_SIMPLEX,
        max(0.55, h / 650),
        (0, 0, 0),
        2,
        cv2.LINE_AA,
    )


def load_snapshot(camera: str, event_id: str, ts: float):
    # Prefer event snapshot
    try:
        r = requests.get(f"{API}/events/{event_id}/snapshot.jpg", timeout=10)
        if r.status_code == 200 and r.content:
            arr = np.frombuffer(r.content, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is not None:
                return img
    except Exception:
        pass
    # Fallback: camera snapshot at timestamp
    try:
        r = requests.get(
            f"{API}/{camera}/recordings/{ts}/snapshot.jpg", timeout=15
        )
        if r.status_code == 200 and r.content:
            arr = np.frombuffer(r.content, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is not None:
                return img
    except Exception:
        pass
    return None


def main():
    db = find_db()
    conn = sqlite3.connect(db)
    cur = conn.cursor()
    # peewee table name is typically reviewsegment
    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    table = "reviewsegment" if "reviewsegment" in tables else None
    if not table:
        for t in tables:
            if "review" in t.lower():
                table = t
                break
    if not table:
        raise SystemExit(f"no review table in {tables}")

    rows = list(
        cur.execute(
            f"SELECT id, camera, severity, start_time, data, thumb_path FROM {table} "
            "WHERE severity IN ('loitering','intrusion') ORDER BY start_time DESC LIMIT 30"
        )
    )
    print(f"found {len(rows)} review rows in {table}")

    for rid, camera, severity, start_time, data_raw, thumb_path in rows:
        data = json.loads(data_raw) if isinstance(data_raw, str) else (data_raw or {})
        meta = data.get("metadata") or {}
        dets = data.get("detections") or []
        zones = data.get("zones") or []
        level = meta.get("alert_level") or severity
        color = (40, 180, 255) if severity == "loitering" else (60, 60, 220)

        frame = None
        box = None
        label_bits = ["PERSON", str(level).upper()]
        if meta.get("dwell_seconds") is not None:
            label_bits.append(f"{int(meta['dwell_seconds'])}s")
        if meta.get("identity") and meta.get("identity") != "unknown":
            label_bits.append(str(meta["identity"]))

        for eid in dets:
            try:
                er = requests.get(f"{API}/events/{eid}", timeout=10)
                if er.status_code == 200:
                    ev = er.json()
                    # box may be in data
                    box = (ev.get("data") or {}).get("box") or ev.get("box")
                    if box and len(box) >= 4:
                        # normalized? Frigate usually stores pixel box in data
                        pass
                    frame = load_snapshot(camera, eid, float(start_time))
                    if frame is not None:
                        break
            except Exception as e:
                print("event fetch fail", eid, e)

        if frame is None:
            # try existing thumb as base
            path = thumb_path or str(CLIPS / f"thumb-{camera}-{rid}.webp")
            if os.path.exists(path):
                frame = cv2.imread(path)
            if frame is None:
                print("SKIP no frame", rid)
                continue

        # If box looks normalized (0-1), scale
        if box and len(box) >= 4:
            b = [float(x) for x in box[:4]]
            h, w = frame.shape[:2]
            if max(b) <= 1.5:
                box = [b[0] * w, b[1] * h, b[2] * w, b[3] * h]
            draw_box(frame, box, " · ".join(label_bits), color)
        else:
            # no box — still draw a center attention rect so card isn't plain
            h, w = frame.shape[:2]
            draw_box(
                frame,
                [int(w * 0.25), int(h * 0.15), int(w * 0.75), int(h * 0.95)],
                " · ".join(label_bits),
                color,
            )

        zone = zones[0] if zones else meta.get("zone") or camera
        title = f"{severity.upper()} · {str(level).upper()} · {zone}"
        banner(frame, title, color)

        h, w = frame.shape[:2]
        width = int(THUMB_HEIGHT * w / h)
        out = cv2.resize(frame, (width, THUMB_HEIGHT), interpolation=cv2.INTER_AREA)
        out_path = thumb_path or str(CLIPS / f"thumb-{camera}-{rid}.webp")
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(out_path, out, [int(cv2.IMWRITE_WEBP_QUALITY), 85])
        # also jpg for browsers that dislike octet-stream webp
        jpg_path = out_path.replace(".webp", ".jpg")
        cv2.imwrite(jpg_path, out, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        print("WROTE", out_path, "and", jpg_path)


if __name__ == "__main__":
    main()
