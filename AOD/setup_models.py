"""Download YOLO weights into the local models folder."""
from pathlib import Path

from ultralytics import YOLO

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
MODEL_PATH = MODELS_DIR / "yolov8s.pt"


def main():
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    print("Downloading YOLOv8s weights (first run only)...")
    model = YOLO("yolov8s.pt")
    model.save(str(MODEL_PATH))
    print(f"Saved model to: {MODEL_PATH}")


if __name__ == "__main__":
    main()
