# Frigate Notification Service Setup Guide

This guide will help you set up email, SMS, and WhatsApp notifications for weapon detection in Frigate.

## 📋 Table of Contents

- [Features](#features)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running the Service](#running-the-service)
- [Troubleshooting](#troubleshooting)

## ✨ Features

- ✅ **Email Notifications** with snapshot attachments
- ✅ **SMS Notifications** via Twilio
- ✅ **WhatsApp Notifications** via Twilio
- ✅ **Cooldown mechanism** to prevent notification spam
- ✅ **Customizable object detection** (knife, weapons, etc.)
- ✅ **Real-time MQTT monitoring**

## 📦 Prerequisites

1. **Python 3.8+** installed
2. **Frigate** running with MQTT enabled
3. **MQTT Broker** (Mosquitto) running
4. **Email account** (Gmail recommended)
5. **Twilio account** (optional, for SMS/WhatsApp)

## 🚀 Installation

### Step 1: Install Python Dependencies

```bash
cd d:\sms-vision-ai-surveillance-dev
pip install -r requirements-notifications.txt
```

### Step 2: Configure Environment Variables

Copy the example environment file and edit it:

```bash
copy .env.notifications.example .env.notifications
```

Edit `.env.notifications` with your actual credentials.

## ⚙️ Configuration

### Email Setup (Gmail)

1. **Enable 2-Factor Authentication** on your Gmail account
2. **Generate an App Password**:
   - Go to <https://myaccount.google.com/apppasswords>
   - Select "Mail" and "Windows Computer"
   - Copy the generated 16-character password

3. **Update `.env.notifications`**:

```env
EMAIL_ENABLED=true
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-16-char-app-password
EMAIL_FROM=your-email@gmail.com
EMAIL_TO=recipient@example.com
```

### SMS/WhatsApp Setup (Twilio)

1. **Create a Twilio Account**: <https://www.twilio.com/try-twilio>
2. **Get your credentials**:
   - Account SID
   - Auth Token
   - Phone Number (for SMS)
   - WhatsApp-enabled number (for WhatsApp)

3. **Update `.env.notifications`**:

```env
SMS_ENABLED=true
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=your-auth-token
TWILIO_FROM_NUMBER=+1234567890
SMS_TO_NUMBERS=+1234567890,+0987654321

# For WhatsApp
WHATSAPP_ENABLED=true
```

### Frigate Configuration

Make sure your Frigate config has MQTT enabled:

```yaml
mqtt:
  enabled: true
  host: mosquitto
  port: 1883
```

## 🏃 Running the Service

### Option 1: Run Directly

```bash
cd d:\sms-vision-ai-surveillance-dev
python notification_service.py
```

### Option 2: Run as Background Service (Windows)

Create a batch file `start_notifications.bat`:

```batch
@echo off
cd /d d:\sms-vision-ai-surveillance-dev
python notification_service.py
pause
```

### Option 3: Add to Docker Compose

Add this service to your `docker-compose.yml`:

```yaml
  notification-service:
    image: python:3.11-slim
    container_name: frigate-notifications
    restart: unless-stopped
    volumes:
      - D:\sms-vision-ai-surveillance-dev:/app
    working_dir: /app
    command: >
      sh -c "pip install -r requirements-notifications.txt && 
             python notification_service.py"
    env_file:
      - .env.notifications
    depends_on:
      - mosquitto
      - frigate
    networks:
      - default
```

## 🧪 Testing

### Test Email Notifications

1. Run the notification service
2. Trigger a knife detection in Frigate (hold a knife in front of camera)
3. Check your email inbox

### Test MQTT Connection

```bash
# Subscribe to Frigate events manually
docker exec -it mosquitto mosquitto_sub -t "frigate/events" -v
```

## 🔧 Troubleshooting

### Email Not Sending

**Problem**: "Authentication failed" error

**Solution**:

- Make sure you're using an App Password, not your regular Gmail password
- Enable "Less secure app access" (not recommended) OR use App Passwords
- Check SMTP server and port settings

### SMS Not Sending

**Problem**: Twilio authentication error

**Solution**:

- Verify your Account SID and Auth Token
- Make sure your Twilio account is active
- Check that you have credits in your Twilio account
- Verify phone numbers are in E.164 format (+1234567890)

### No Notifications Received

**Problem**: Service runs but no notifications

**Solution**:

1. Check if MQTT is working:

   ```bash
   docker logs mosquitto
   ```

2. Check if Frigate is publishing events:

   ```bash
   docker exec -it mosquitto mosquitto_sub -t "frigate/#" -v
   ```

3. Verify `WATCHED_OBJECTS` matches your Frigate object labels
4. Check cooldown period hasn't been triggered

### Connection Refused to MQTT

**Problem**: Can't connect to MQTT broker

**Solution**:

- Make sure Mosquitto is running: `docker ps | findstr mosquitto`
- Check MQTT_HOST is correct (use `localhost` if running outside Docker)
- Verify port 1883 is accessible

## 📊 Monitoring

View logs in real-time:

```bash
# If running directly
python notification_service.py

# If running in Docker
docker logs -f frigate-notifications
```

## 🎯 Customization

### Change Watched Objects

Edit `.env.notifications`:

```env
WATCHED_OBJECTS=knife,gun,rifle,weapons
```

### Adjust Cooldown Period

```env
COOLDOWN_SECONDS=300  # 5 minutes between notifications
```

### Change Frigate URL

```env
FRIGATE_URL=http://192.168.51.72:5001
```

## 📱 Alternative Notification Methods

### Using Pushover

Install pushover library:

```bash
pip install python-pushover
```

Add to `notification_service.py`:

```python
from pushover import init, Client

init("your-api-token")
Client("your-user-key").send_message("Alert!", title="Weapon Detected")
```

### Using Telegram

Install telegram library:

```bash
pip install python-telegram-bot
```

### Using Discord Webhooks

```python
import requests

webhook_url = "your-discord-webhook-url"
data = {"content": "🚨 Weapon detected!"}
requests.post(webhook_url, json=data)
```

## 🔐 Security Best Practices

1. **Never commit `.env.notifications`** to version control
2. **Use App Passwords** instead of main account passwords
3. **Restrict MQTT access** with authentication
4. **Use HTTPS** for Frigate if exposing to internet
5. **Regularly rotate** API keys and passwords

## 📞 Support

For issues or questions:

- Check Frigate logs: `docker logs frigate`
- Check MQTT logs: `docker logs mosquitto`
- Review notification service logs

## 🎉 Success

Once configured, you should receive notifications whenever a weapon is detected by Frigate!

Example notification:

```
🚨 SECURITY ALERT: KNIFE Detected!
Camera: Hikvision_Cam
Confidence: 85%
Time: 2026-01-21 15:30:00
```
