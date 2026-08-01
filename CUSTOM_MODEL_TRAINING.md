# 🧠 How to Train a Custom Model (Local Method)

If you want to detect a new object (like a specific uniform, a type of weapon not in the standard list, or a pet), you can train your own AI model locally.

## 📋 Step 1: Collect Images

To train an AI, you need **at least 50-100 images** of the object you want to detect.

### 📸 Ways to get images

1. **Use Frigate Snapshots**:
    * Walk around the camera holding the object.
    * Download the snapshots from Frigate's "Events" or "Export" feature.
2. **Take Photos with Phone**:
    * Take clear photos of the object from different angles and lighting.
    * Transfer them to your PC.

## 🏷️ Step 2: Label Your Images

Computers don't know what's in the image until you tell them. Use a tool like **CVAT** or **Roboflow** (web-based) or **LabelImg** (local).

### Using [Roboflow](https://roboflow.com/) (Recommended - Easiest)

1. Create a free account.
2. Create a Project (Detection).
3. Upload your images.
4. Draw a box around your object in every image.
5. **Generate Dataset**:
    * Choose format: **YOLOv8**
    * Select "Download Zip" to your computer.

## 📂 Step 3: Setup Dataset

1. Extract the zip file to: `d:\sms-vision-ai-surveillance-dev\models\custom_dataset\`
2. It should look like this:

    ```
    custom_dataset/
    ├── data.yaml
    ├── train/
    │   ├── images/
    │   └── labels/
    └── valid/
        ├── images/
        └── labels/
    ```

## 🚂 Step 4: Train the Model

1. Open a terminal in `d:\sms-vision-ai-surveillance-dev\`
2. Install the training tool:

    ```bash
    pip install ultralytics
    ```

3. Run the training script (I created `train_custom_model.py` for you):

    ```bash
    python train_custom_model.py
    ```

## 📥 Step 5: Use in Frigate

1. After training, your new model will be saved as `best.pt`.
2. Move it to your config folder (`/models`).
3. Update `config.yaml` to use it.

```yaml
model:
  path: /config/models/best.pt
  labelmap_path: /config/models/labelmap.txt # If needed
```
