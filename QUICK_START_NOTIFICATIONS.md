# 🚀 Quick Start: Weapon Detection Notifications

## What You Have Now

✅ **Frigate** - Running with knife detection configured  
✅ **MQTT** - Mosquitto broker for event messaging  
✅ **Notification Service** - Python script to send alerts  

## 🎯 Quick Setup (5 Minutes)

### Step 1: Configure Email Notifications

1. **Copy the example config:**

   ```bash
   copy .env.notifications.example .env.notifications
   ```

2. **Edit `.env.notifications`** and add your Gmail:

   ```env
   EMAIL_ENABLED=true
   SMTP_USERNAME=your-email@gmail.com
   SMTP_PASSWORD=your-app-password
   EMAIL_TO=where-to-send@example.com
   ```

3. **Get Gmail App Password:**
   - Go to: <https://myaccount.google.com/apppasswords>
   - Generate password for "Mail" app
   - Copy the 16-character password
   - Paste it as `SMTP_PASSWORD`

### Step 2: Install Dependencies

```bash
cd d:\sms-vision-ai-surveillance-dev
pip install -r requirements-notifications.txt
```

### Step 3: Start the Service

**Double-click:** `start_notifications.bat`

OR run manually:

```bash
python notification_service.py
```

### Step 4: Test It

1. Open Frigate: <http://192.168.51.72:5001>
2. Hold a knife in front of your camera
3. Check your email! 📧

## 📱 Add SMS Notifications (Optional)

### Using Twilio (Free Trial Available)

1. **Sign up:** <https://www.twilio.com/try-twilio>
2. **Get free $15 credit** for testing
3. **Copy credentials** from Twilio Console:
   - Account SID
   - Auth Token  
   - Phone Number

4. **Update `.env.notifications`:**

   ```env
   SMS_ENABLED=true
   TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxx
   TWILIO_AUTH_TOKEN=your-token
   TWILIO_FROM_NUMBER=+1234567890
   SMS_TO_NUMBERS=+1234567890
   ```

5. **Restart the service**

## 🔍 Troubleshooting

### "Can't connect to MQTT"

- Make sure Mosquitto is running: `docker ps | findstr mosquitto`
- Check MQTT_HOST in `.env.notifications` (should be `localhost`)

### "Email authentication failed"

- Use App Password, not your regular Gmail password
- Enable 2-Factor Authentication first

### "No notifications received"

- Check if knife is being detected in Frigate UI
- Look at the console output for errors
- Verify `WATCHED_OBJECTS=knife` in `.env.notifications`

## 📊 What Gets Sent

### Email Example

```
Subject: 🚨 SECURITY ALERT: KNIFE Detected!

Object Detected: KNIFE
Camera: Hikvision_Cam
Confidence: 85%
Time: 2026-01-21 15:30:00

[Snapshot image attached]
```

### SMS Example

```
🚨 ALERT: KNIFE detected on Hikvision_Cam 
at 2026-01-21 15:30:00. Confidence: 85%
```

## ⚙️ Configuration Options

### Change Detection Objects

```env
WATCHED_OBJECTS=knife,gun,rifle,weapons
```

### Adjust Cooldown (prevent spam)

```env
COOLDOWN_SECONDS=60  # Wait 60 seconds between alerts
```

### Multiple Email Recipients

```env
EMAIL_TO=person1@example.com,person2@example.com,person3@example.com
```

## 🎯 Next Steps

1. ✅ **Test email notifications** - Hold knife in front of camera
2. 📱 **Add SMS** (optional) - Sign up for Twilio
3. 🔧 **Customize settings** - Adjust cooldown, watched objects
4. 🚀 **Run 24/7** - Set up as Windows service or Docker container

## 📖 Full Documentation

See `NOTIFICATION_SETUP.md` for:

- WhatsApp notifications
- Running as Docker service
- Advanced customization
- Alternative notification methods

## ✅ Success Checklist

- [ ] `.env.notifications` file created and configured
- [ ] Python dependencies installed
- [ ] Notification service running
- [ ] Test notification received
- [ ] Frigate detecting knives properly

## 🆘 Need Help?

Check the logs:

```bash
# Frigate logs
docker logs frigate --tail 50

# MQTT logs  
docker logs mosquitto --tail 50

# Notification service logs
# (shown in console when running)
```

---

**You're all set!** 🎉

Your system will now send notifications whenever a weapon is detected!
