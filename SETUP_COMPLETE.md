# ✅ SETUP COMPLETE - Quick Reference Guide

## 🎉 What's Been Configured

### 1. ✅ Face Recognition - ENABLED

- **Status**: Active in Frigate
- **Model**: Small (CPU-optimized)
- **Access**: <http://192.168.51.72:5001/settings> → Face Recognition

### 2. ✅ Knife Detection - OPTIMIZED

- **Threshold**: 0.4 (improved sensitivity)
- **Min Score**: 0.3 (catches edge cases)

### 3. ✅ Notification System - READY

- **Email**: <hsabbasi77@gmail.com>
- **Config File**: `.env.notifications` (created)
- **Status**: Needs Gmail App Password

---

## 🚀 NEXT STEPS (2 Minutes)

### Step 1: Get Gmail App Password

1. **Go to**: <https://myaccount.google.com/apppasswords>
2. **Sign in** with <hsabbasi77@gmail.com>
3. **Enable 2-Factor Authentication** (if not already enabled)
4. **Create App Password**:
   - Select app: "Mail"
   - Select device: "Windows Computer"
   - Click "Generate"
5. **Copy the 16-character password** (e.g., `abcd efgh ijkl mnop`)

### Step 2: Update Configuration

1. **Open** `.env.notifications` file
2. **Find this line**:

   ```
   SMTP_PASSWORD=your-gmail-app-password-here
   ```

3. **Replace with your actual password**:

   ```
   SMTP_PASSWORD=abcdefghijklmnop
   ```

   (Remove spaces from the password)
4. **Save** the file

### Step 3: Start Notification Service

**Option A - Double Click:**

- Just double-click: `start_notifications.bat`

**Option B - Command Line:**

```bash
cd d:\sms-vision-ai-surveillance-dev
python notification_service.py
```

### Step 4: Test Everything

1. **Open Frigate**: <http://192.168.51.72:5001>
2. **Test knife detection**: Hold a knife in front of camera
3. **Check your email**: <hsabbasi77@gmail.com>
4. **Test face recognition**:
   - Go to Settings → Face Recognition
   - Add faces from detected person events

---

## 📧 What You'll Receive

### Email Alert Example

```
From: hsabbasi77@gmail.com
To: hsabbasi77@gmail.com
Subject: 🚨 SECURITY ALERT: KNIFE Detected!

Object Detected: KNIFE
Camera: Hikvision_Cam
Confidence: 85%
Time: 2026-01-21 15:52:00

[Snapshot Image Attached]

View Event: http://192.168.51.72:5001/events/1234567890
```

---

## 🔍 Face Recognition Setup

### How to Add Faces

1. **Go to**: <http://192.168.51.72:5001/events>
2. **Find person detection events**
3. **Click on a person's face**
4. **Assign a name** (e.g., "John", "Security Guard", etc.)
5. **Frigate will learn** and recognize this person in future

### Face Recognition Features

- ✅ Automatic person identification
- ✅ Names appear as sub-labels
- ✅ Filter events by person name
- ✅ Notifications include person names

---

## 🎯 Current Configuration

### Frigate Config (`config/config.yaml`)

```yaml
face_recognition:
  enabled: true
  model_size: small

objects:
  track:
    - person
    - knife
  filters:
    knife:
      threshold: 0.4
      min_score: 0.3
```

### Notification Config (`.env.notifications`)

```env
EMAIL_ENABLED=true
SMTP_USERNAME=hsabbasi77@gmail.com
SMTP_PASSWORD=your-gmail-app-password-here  # ← UPDATE THIS
EMAIL_TO=hsabbasi77@gmail.com

WATCHED_OBJECTS=knife,weapons,person
FRIGATE_URL=http://192.168.51.72:5001
```

---

## ✅ Checklist

- [x] Face recognition enabled in Frigate
- [x] Knife detection optimized
- [x] `.env.notifications` file created
- [x] Email configured (<hsabbasi77@gmail.com>)
- [ ] **TODO**: Get Gmail App Password
- [ ] **TODO**: Update SMTP_PASSWORD in `.env.notifications`
- [ ] **TODO**: Run `start_notifications.bat`
- [ ] **TODO**: Test knife detection
- [ ] **TODO**: Add faces to recognition system

---

## 🔧 Troubleshooting

### Face Recognition Not Working?

- **Check**: Frigate logs for errors
- **Verify**: "person" is being detected first
- **Wait**: Face model downloads on first run (may take a minute)
- **Restart**: `docker restart frigate`

### Notifications Not Sending?

- **Check**: Gmail App Password is correct
- **Verify**: No spaces in the password
- **Test**: SMTP connection with Gmail
- **Review**: Notification service console output

### Commands to Check Status

```bash
# Check Frigate is running
docker ps | findstr frigate

# View Frigate logs
docker logs frigate --tail 50

# Check if face recognition is loading
docker logs frigate | findstr -i "face"
```

---

## 📱 Access Points

- **Frigate UI**: <http://192.168.51.72:5001>
- **Face Recognition**: <http://192.168.51.72:5001/settings> (scroll to Face Recognition)
- **Events**: <http://192.168.51.72:5001/events>
- **Live View**: <http://192.168.51.72:5001/cameras>

---

## 🎓 Pro Tips

### For Better Face Recognition

1. **Good lighting** - Ensure faces are well-lit
2. **Clear view** - Face should be facing camera
3. **Multiple angles** - Add same person from different angles
4. **Regular updates** - Add new faces as they appear

### For Better Knife Detection

1. **Test different angles** - Knives may not detect from all angles
2. **Good lighting** - Metallic surfaces need good light
3. **Clear view** - Object should be clearly visible
4. **Adjust threshold** - Lower if missing detections, raise if too many false positives

---

## 🆘 Need Help?

### View Logs

```bash
# Frigate
docker logs frigate --tail 100 --follow

# Notification Service
# (shown in console when running start_notifications.bat)
```

### Common Issues

**"Authentication failed" for email**

- Use App Password, not regular Gmail password
- Remove spaces from password
- Enable 2-Factor Authentication first

**"Face recognition disabled" in UI**

- Wait 1-2 minutes for model to download
- Check Frigate logs: `docker logs frigate`
- Restart Frigate: `docker restart frigate`

---

## 🎉 You're Ready

### Final Steps

1. ✅ Get Gmail App Password
2. ✅ Update `.env.notifications`
3. ✅ Run `start_notifications.bat`
4. ✅ Test and enjoy!

**Your system is now configured for:**

- 🔪 Weapon detection
- 👤 Face recognition
- 📧 Email notifications
- 🎥 24/7 surveillance

---

**Last Updated**: 2026-01-21 15:52  
**Status**: ✅ Ready for Gmail App Password  
**Email**: <hsabbasi77@gmail.com>
