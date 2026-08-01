# 🛡️ Master Documentation: SMS Vision AI Surveillance System

This document provides a comprehensive overview of the **SMS Vision AI Surveillance System**, an integrated AI-powered NVR and notification platform built on **Frigate**.

---

## 🏗️ System Architecturep 

The system operates as a data pipeline from camera capture to multi-channel alerting:

1.  **Camera Streams**: Cameras (e.g., Hikvision) provide RTSP streams.
2.  **Frigate NVR**: 
    - Captures and records video.
    - Uses **YOLOv8** (on CPU or Coral TPU) for real-time object detection.
    - Specifically optimized for **knife** and **weapon** detection.
    - Provides a Web UI and REST API on port `5000`.
3.  **MQTT Broker (Mosquitto)**:
    - Frigate publishes detection events to MQTT topics (e.g., `frigate/events`).
4.  **Notification Service (Python)**:
    - Subscribes to MQTT topics.
    - Processes events, filters by object type (e.g., "knife").
    - Implements a **cooldown mechanism** to prevent alert fatigue.
    - Sends notifications via **Email (Gmail)**, **SMS (Twilio)**, and **WhatsApp**.

---

## 🚀 Key Features

- **Real-time Weapon Detection**: Detects knives and weapons using an optimized YOLOv8 model.
- **Multi-Channel Alerting**:
    - **Email**: Detailed alerts with snapshot attachments via SMTP.
    - **SMS**: Rapid alerts via Twilio.
    - **WhatsApp**: Rich media alerts via Twilio Sandbox or API.
- **Network Accessibility**: Configured to be accessible across the local network (default IP: `192.168.51.72`).
- **Flexible Deployment**: Fully containerized using Docker and Docker Compose.
- **Scalable Storage**: Automated recording and snapshot management.

---

## 🛠️ Installation & Setup

### Prerequisites
- **Docker & Docker Compose**: For containerized services.
- **Python 3.11+**: For the Notification Service.
- **Network Camera**: RTSP-compatible hardware.

### 1. Build and Run via Docker
To build the Frigate image and start the container:

```powershell
# Prepare version files
Set-Content -Path "frigate/version.py" -Value 'VERSION = "0.17.0"'
Set-Content -Path "web/.env" -Value 'VITE_GIT_COMMIT_HASH=unknown'

# Build the image
docker buildx build --target=frigate --file docker/main/Dockerfile . --tag frigate:latest --load

# Run the container
docker run --rm -d --shm-size=512m --publish=5000:5000 --volume="${PWD}/config:/config" --volume="${PWD}/debug:/media/frigate" frigate:latest
```

### 2. Notification Service Setup
1.  Navigate to the project root.
2.  Install dependencies: `pip install -r requirements-notifications.txt`
3.  Configure `.env.notifications` (use `.env.notifications.example` as a template).
4.  Launch the service: `python notification_service.py` (or use `start_notifications.bat`).

---

## ⚙️ Configuration

### Frigate (`config/config.yaml`)
Core detection settings:
```yaml
objects:
  track:
    - person
    - knife
  filters:
    knife:
      threshold: 0.4  # Detection sensitivity
      min_score: 0.3  # Minimum confidence
```

### Notifications (`.env.notifications`)
```env
EMAIL_ENABLED=true
SMTP_SERVER=smtp.gmail.com
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-app-password
EMAIL_TO=recipient@example.com

WATCHED_OBJECTS=knife,weapons
COOLDOWN_SECONDS=60
```

---

## 🔍 Troubleshooting

| Issue | Potential Cause | Solution |
| :--- | :--- | :--- |
| **Port 5000 Access Failed** | Port conflict | Verify no other container or service is using port 5000. |
| **Low Confidence Detections** | Ambiguous lighting/angle | Lower `threshold` in `config.yaml` or improve camera placement. |
| **No Notifications** | MQTT Communication issues | Check `mosquitto` logs and verify `WATCHED_OBJECTS` matches Frigate labels. |
| **SHM Size Warning** | Shared memory too low | Increase `--shm-size` to at least `256m` (ideally `512m`). |

---

## 📂 Project Structure

- `frigate/`: Core Python backend logic.
- `web/`: React-based frontend dashboard.
- `docker/`: Build scripts and Dockerfiles.
- `config/`: Configuration files and YAML templates.
- `models/`: Detection models (YOLOv8) and datasets.
- `migrations/`: Database schema evolution scripts.

---

## 🔐 Security Best Practices
- **App Passwords**: Never use your primary Gmail password; use a designated App Password.
- **Local Network Only**: Keep the Frigate UI behind a firewall or VPN if possible.
- **Regular Backups**: Regularly backup the `config/config.yaml` file.
