# 🛡️ SMS Vision AI Surveillance System

## Weapon Detection with Real-Time Notifications

A complete AI-powered surveillance system using Frigate NVR for weapon detection with multi-channel notifications (Email, SMS, WhatsApp).

---

## 🎯 Features

- ✅ **Real-time Weapon Detection** - Detects knives and weapons using YOLOv8
- ✅ **Multi-Channel Alerts** - Email, SMS, and WhatsApp notifications
- ✅ **Snapshot Attachments** - Visual evidence with every alert
- ✅ **Network Accessible** - Access from any device on your network
- ✅ **Spam Prevention** - Configurable cooldown between alerts
- ✅ **Custom Training Ready** - Supports custom weapon detection models

---

## 🚀 Quick Start

### 1. Access Frigate

```
http://192.168.51.72:5001
```

### 2. Set Up Notifications (5 minutes)

```bash
# Navigate to project
cd d:\sms-vision-ai-surveillance-dev

# Copy and configure environment
copy .env.notifications.example .env.notifications
notepad .env.notifications

# Install dependencies
pip install -r requirements-notifications.txt

# Start notification service
start_notifications.bat
```

### 3. Configure Email (Gmail)

1. Get App Password: <https://myaccount.google.com/apppasswords>
2. Edit `.env.notifications`:

   ```env
   EMAIL_ENABLED=true
   SMTP_USERNAME=your-email@gmail.com
   SMTP_PASSWORD=your-16-char-app-password
   EMAIL_TO=recipient@example.com
   ```

### 4. Test Detection

1. Open Frigate UI
2. Hold a knife in front of camera
3. Check your email! 📧

---

## 📊 System Architecture

![System Architecture](notification_system_diagram.png)

```
Camera → Frigate (AI Detection) → MQTT Broker → Notification Service
                                                         ↓
                                    Email + SMS + WhatsApp
```

---

## 📁 Project Structure

```
d:\sms-vision-ai-surveillance-dev\
│
├── 📄 notification_service.py          # Main notification script
├── 📄 requirements-notifications.txt   # Dependencies
├── 📄 start_notifications.bat          # Windows launcher
│
├── ⚙️ .env.notifications.example       # Config template
├── ⚙️ .env.notifications              # Your config (create this)
│
├── 📖 SYSTEM_SUMMARY.md               # Complete system overview
├── 📖 QUICK_START_NOTIFICATIONS.md    # 5-minute setup guide
├── 📖 NOTIFICATION_SETUP.md           # Detailed setup guide
│
├── config\
│   └── config.yaml                    # Frigate configuration
│
├── models\
│   ├── datasets\
│   │   └── data.yaml                  # Weapons dataset config
│   ├── yolov8n.pt                     # YOLOv8 nano model
│   └── yolov8s.pt                     # YOLOv8 small model
│
├── frigate\                           # Frigate source code
├── web\                               # Web interface
└── storage\                           # Recordings & snapshots
```

---

## 🔧 Configuration

### Frigate Settings (`config/config.yaml`)

```yaml
# Object Detection
objects:
  track:
    - person
    - car
    - knife
  filters:
    knife:
      threshold: 0.4      # Detection sensitivity
      min_score: 0.3      # Minimum confidence

# MQTT Integration
mqtt:
  enabled: true
  host: mosquitto
  port: 1883

# Camera Configuration
cameras:
  Hikvision_Cam:
    ffmpeg:
      inputs:
        - path: rtsp://admin:password@192.168.51.250:554/Streaming/Channels/102
          roles: [detect]
    detect:
      width: 640
      height: 480
      fps: 5
```

### Notification Settings (`.env.notifications`)

```env
# Email
EMAIL_ENABLED=true
SMTP_SERVER=smtp.gmail.com
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-app-password
EMAIL_TO=recipient@example.com

# SMS (Optional - Twilio)
SMS_ENABLED=false
TWILIO_ACCOUNT_SID=ACxxxxxxxx
TWILIO_AUTH_TOKEN=your-token
TWILIO_FROM_NUMBER=+1234567890
SMS_TO_NUMBERS=+1234567890

# WhatsApp (Optional - Twilio)
WHATSAPP_ENABLED=false

# Detection Settings
WATCHED_OBJECTS=knife,weapons
COOLDOWN_SECONDS=60
FRIGATE_URL=http://192.168.51.72:5001
```

---

## 📱 Notification Examples

### Email Alert

```
Subject: 🚨 SECURITY ALERT: KNIFE Detected!

Object Detected: KNIFE
Camera: Hikvision_Cam
Confidence: 85%
Time: 2026-01-21 15:30:00
Event ID: 1234567890

[Snapshot Image Attached]

View Event: http://192.168.51.72:5001/events/1234567890
```

### SMS Alert

```
🚨 ALERT: KNIFE detected on Hikvision_Cam 
at 2026-01-21 15:30:00. Confidence: 85%
```

---

## 🛠️ Installation

### Prerequisites

- ✅ Docker & Docker Compose
- ✅ Python 3.8+
- ✅ Windows 10/11
- ✅ Network camera (RTSP)

### Docker Services

```bash
# Start all services
docker-compose up -d

# Check status
docker ps

# View logs
docker logs frigate
docker logs mosquitto
```

### Python Dependencies

```bash
pip install -r requirements-notifications.txt
```

**Includes:**

- `paho-mqtt` - MQTT client
- `python-dotenv` - Environment variables
- `requests` - HTTP requests
- `twilio` - SMS/WhatsApp (optional)

---

## 🧪 Testing

### Test Frigate Detection

1. Open Frigate: <http://192.168.51.72:5001>
2. Go to camera live view
3. Hold a knife in front of camera
4. Check Events page for detections

### Test MQTT Connection

```bash
# Subscribe to all Frigate events
docker exec -it mosquitto mosquitto_sub -t "frigate/#" -v
```

### Test Notifications

```bash
# Run notification service with debug output
python notification_service.py
```

---

## 📖 Documentation

| Document | Description |
|----------|-------------|
| `SYSTEM_SUMMARY.md` | Complete system overview and changes |
| `QUICK_START_NOTIFICATIONS.md` | 5-minute setup guide |
| `NOTIFICATION_SETUP.md` | Detailed notification configuration |
| `models/README.md` | Custom model training guide |

---

## 🔍 Troubleshooting

### Frigate Not Detecting Knives

**Solution:**

- Lower threshold in `config.yaml`
- Check camera lighting
- Verify object is in frame
- Review Frigate debug logs

### No Notifications Received

**Solution:**

1. Check MQTT broker: `docker logs mosquitto`
2. Verify Frigate events: `docker exec -it mosquitto mosquitto_sub -t "frigate/events"`
3. Check notification service logs
4. Verify `.env.notifications` settings

### Email Authentication Failed

**Solution:**

- Use Gmail App Password, not regular password
- Enable 2-Factor Authentication
- Check SMTP settings

### Can't Access Frigate UI

**Solution:**

- Verify Docker container running: `docker ps`
- Check port binding: `192.168.51.72:5001`
- Restart Frigate: `docker restart frigate`

---

## 🎓 Advanced Features

### Custom Weapon Detection Model

Train your own model using the included dataset:

```bash
cd models
jupyter notebook yolo-v8.ipynb
```

See `models/README.md` for training guide.

### Run as Windows Service

Use NSSM (Non-Sucking Service Manager):

```bash
nssm install FrigateNotifications "C:\Python\python.exe" "d:\sms-vision-ai-surveillance-dev\notification_service.py"
nssm start FrigateNotifications
```

### Docker Compose Integration

Add to `docker-compose.yml`:

```yaml
notification-service:
  image: python:3.11-slim
  container_name: frigate-notifications
  restart: unless-stopped
  volumes:
    - ./:/app
  working_dir: /app
  command: sh -c "pip install -r requirements-notifications.txt && python notification_service.py"
  env_file:
    - .env.notifications
```

---

## 🔐 Security Best Practices

- ✅ Never commit `.env.notifications` to version control
- ✅ Use App Passwords instead of main account passwords
- ✅ Enable MQTT authentication in production
- ✅ Use HTTPS for Frigate if exposing to internet
- ✅ Regularly rotate API keys and passwords
- ✅ Restrict camera access to local network

---

## 📊 Performance Tuning

### Optimize Detection

```yaml
# Faster detection (lower accuracy)
detect:
  fps: 3
  width: 320
  height: 240

# Better accuracy (slower)
detect:
  fps: 10
  width: 1280
  height: 720
```

### Reduce False Positives

```yaml
filters:
  knife:
    threshold: 0.6      # Higher = fewer false positives
    min_score: 0.5      # Higher = stricter filtering
```

---

## 🤝 Contributing

Contributions welcome! Areas for improvement:

- Additional notification channels (Telegram, Discord, Slack)
- Web dashboard for notification history
- Machine learning model improvements
- Multi-language support

---

## 📞 Support

### Logs

```bash
# Frigate
docker logs frigate --tail 100 --follow

# MQTT
docker logs mosquitto --tail 50

# Notification Service
python notification_service.py  # Console output
```

### Resources

- Frigate Docs: <https://docs.frigate.video>
- MQTT: <https://mqtt.org>
- YOLOv8: <https://docs.ultralytics.com>

---

## 📝 License

MIT License - See LICENSE file for details

---

## ✅ Status

- ✅ Frigate: Running on <http://192.168.51.72:5001>
- ✅ MQTT: Enabled and configured
- ✅ Detection: Knife detection optimized
- ✅ Notifications: Ready to configure
- ✅ Documentation: Complete

---

## 🎉 You're Ready

Your weapon detection system is fully configured and ready to deploy!

**Next Steps:**

1. ✅ Configure `.env.notifications`
2. ✅ Run `start_notifications.bat`
3. ✅ Test with knife detection
4. ✅ Receive your first alert!

**Stay Safe!** 🛡️

---

*Last Updated: 2026-01-21*  
*Version: 1.0.0*
