from ultralytics import YOLO
import os

# ----------------- CONFIGURATION -----------------
# Path to your dataset's YAML file (Download this from Roboflow or create manually)
DATASET_YAML = r"d:\sms-vision-ai-surveillance-dev\models\custom_dataset\data.yaml"

# How many times to iterate over the data (More is usually better, but takes longer)
EPOCHS = 50 

# Image size (640 is standard for YOLOv8)
IMG_SIZE = 640
# -------------------------------------------------

def train():
    print("🚀 Starting Custom Model Training...")
    
    # Check if dataset exists
    if not os.path.exists(DATASET_YAML):
        print(f"❌ Error: Dataset config not found at: {DATASET_YAML}")
        print("   Please create the dataset folder and 'data.yaml' first.")
        print("   See CUSTOM_MODEL_TRAINING.md for instructions.")
        return

    # Load a model
    # 'yolov8n.pt' is the 'Nano' model (Fastest/Smallest) - Recommended for generic PCs
    # 'yolov8s.pt' is the 'Small' model (More accurate, slower)
    model = YOLO('yolov8n.pt') 

    # Train the model
    print(f"🏋️ Training for {EPOCHS} epochs...")
    results = model.train(
        data=DATASET_YAML, 
        epochs=EPOCHS, 
        imgsz=IMG_SIZE,
        project=r"d:\sms-vision-ai-surveillance-dev\models\training_results",
        name="my_custom_model"
    )

    print("✅ Training Complete!")
    print(f"💾 Best model saved at: {results.save_dir}\\weights\\best.pt")
    
    # Export to formats Frigate can use
    print("📦 Exporting model for Frigate...")
    try:
        # Export to ONNX (For OpenVINO / TensorRT / CPU)
        print("   - Exporting to ONNX...")
        model.export(format="onnx")
        
        # Export to TFLite (For Google Coral / CPU)
        print("   - Exporting to TFLite...")
        model.export(format="tflite")
        
        print(f"✅ Export Complete! Check {results.save_dir}\\weights\\ for .onnx and .tflite files.")
    except Exception as e:
        print(f"⚠️ Export failed: {e}")
        print("   You may need to install export dependencies: pip install onnx onnxsim tensorflow")

    print("👉 Copy 'best.onnx' (or tflite) to your Frigate config folder to use it.")

if __name__ == '__main__':
    # Install ultralytics if missing
    try:
        import ultralytics
        train()
    except ImportError:
        print("⚠️ 'ultralytics' library is missing.")
        print("   Installing it now...")
        os.system("pip install ultralytics")
        print("   Please run the script again.")
