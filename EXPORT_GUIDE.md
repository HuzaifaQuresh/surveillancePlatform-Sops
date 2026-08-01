# 📹 Frigate Export Feature - Complete Guide

## ✅ Export is Working

The "No exports found" message is **normal** - it just means you haven't created any exports yet. The feature is working correctly!

---

## 🎯 What is Export?

Export allows you to save specific video clips from your recordings as MP4 files that you can:

- Download to your computer
- Share with others
- Keep permanently (even after recordings are deleted)
- Use as evidence

---

## 🚀 How to Create an Export (3 Methods)

### **Method 1: From Events Page** (Easiest)

1. **Go to Events**: <http://192.168.51.72:5001/events>
2. **Find an event** (person detection, knife detection, etc.)
3. **Click on the event** to view details
4. **Look for the Export/Download icon** (📥 or ⬇️)
5. **Click it** and configure:
   - Time before event: 30 seconds (default)
   - Time after event: 30 seconds (default)
6. **Click "Submit"** or "Create Export"
7. **Go to Exports page** to download

### **Method 2: From Review/Timeline**

1. **Go to Review**: <http://192.168.51.72:5001/review>
2. **Select your camera** from the dropdown
3. **Navigate to the time** you want to export
4. **Click and drag** on the timeline to select a range
5. **Click "Export" button** (top right)
6. **Name your export** (optional)
7. **Click "Submit"**

### **Method 3: From Recordings**

1. **Go to any camera view**
2. **Click on the timeline** at the bottom
3. **Scrub to find** the moment you want
4. **Right-click** or look for export option
5. **Select time range**
6. **Submit**

---

## 📥 Downloading Your Exports

### Step 1: Check Export Status

1. **Go to**: <http://192.168.51.72:5001/exports>
2. **See your exports** with status:
   - **"In Progress"** - Still processing
   - **"Completed"** - Ready to download
   - **"Failed"** - Something went wrong

### Step 2: Download

1. **Find completed export**
2. **Click Download button** (⬇️)
3. **File saves** to your Downloads folder
4. **Video format**: MP4 (plays anywhere)

---

## ⚙️ Export Configuration

### Default Settings

Exports are automatically configured when recording is enabled. Your current config:

```yaml
record:
  enabled: true  # ✅ Already enabled
```

### Optional: Customize Export Settings

Add this to your `config/config.yaml` if you want to customize:

```yaml
record:
  enabled: true
  retain:
    days: 7  # Keep recordings for 7 days
    mode: motion  # Only keep motion segments
  export:
    timelapse_args: "-vf setpts=0.04*PTS -r 30"  # Optional timelapse settings
```

---

## 🎬 Export Use Cases

### 1. Save Important Events

**Example**: Knife detection

1. Go to Events
2. Find knife detection event
3. Click Export
4. Download and save as evidence

### 2. Create Highlight Clips

**Example**: Daily activity summary

1. Go to Review
2. Select interesting moments
3. Export multiple clips
4. Combine them later

### 3. Share with Others

**Example**: Show something to security team

1. Export the clip
2. Download MP4 file
3. Email or share via USB

### 4. Keep Permanent Records

**Example**: Important incidents

1. Export before recordings are auto-deleted
2. Store on external drive
3. Keep as permanent archive

---

## 🔍 Troubleshooting

### "No exports found"

**This is normal!** It means:

- ✅ Export feature is working
- ❌ You haven't created any exports yet

**Solution**: Create your first export using one of the methods above!

---

### Can't find Export button?

**Check these:**

1. **Make sure you have recordings**:
   - Go to Review page
   - Check if timeline shows recorded segments (blue bars)
   - If no recordings, wait for camera to record

2. **Check recording is enabled**:

   ```bash
   # View Frigate logs
   docker logs frigate | findstr -i "record"
   ```

3. **Verify storage**:
   - Check: `D:\sms-vision-ai-surveillance-dev\storage\recordings`
   - Should have folders with dates

---

### Export stuck "In Progress"

**Reasons**:

- Large time range (takes time to process)
- High resolution recordings
- System busy

**Solutions**:

1. **Wait longer** - Can take 1-5 minutes for large exports
2. **Check Frigate logs**:

   ```bash
   docker logs frigate --tail 50
   ```

3. **Restart Frigate** if stuck:

   ```bash
   docker restart frigate
   ```

---

### Export failed

**Common causes**:

1. **No recordings** for that time period
2. **Disk space** full
3. **Permissions** issue

**Check**:

```bash
# Check disk space
docker exec frigate df -h

# Check export directory
docker exec frigate ls -la /media/frigate/exports
```

---

## 📊 Export Storage

### Where Exports are Stored

**On your computer**:

```
D:\sms-vision-ai-surveillance-dev\storage\exports\
```

**Inside Docker container**:

```
/media/frigate/exports/
```

### Managing Export Storage

Exports take up disk space! Manage them:

1. **Delete old exports** from Exports page
2. **Check storage** regularly
3. **Move to external drive** if needed

---

## 🎯 Quick Start Guide

### Create Your First Export (2 Minutes)

#### **Step 1**: Go to Events

```
http://192.168.51.72:5001/events
```

#### **Step 2**: Find Any Event

- Look for person detections
- Or knife detections
- Or any camera event

#### **Step 3**: Click the Event

- Opens event details
- Shows snapshot
- Shows timeline

#### **Step 4**: Click Export

- Look for download/export icon
- Usually in top right
- Or in event menu

#### **Step 5**: Configure

- **Before**: 30 seconds
- **After**: 30 seconds
- **Name**: Optional

#### **Step 6**: Submit

- Click "Create Export" or "Submit"
- Wait for processing

#### **Step 7**: Download

- Go to Exports page
- Wait for "Completed" status
- Click Download
- Save MP4 file

---

## 💡 Pro Tips

### 1. **Export Important Events Immediately**

Don't wait! Recordings may be deleted after retention period.

### 2. **Use Descriptive Names**

Name exports clearly:

- "Knife_Detection_2026-01-21_16-00"
- "Person_Entry_Morning"
- "Suspicious_Activity_BackDoor"

### 3. **Export Before Deleting**

If you're about to delete an event, export it first!

### 4. **Batch Export**

Export multiple events at once:

- Select time range in Review
- Create one long export
- Or multiple short exports

### 5. **Check Quality**

Before deleting recordings:

- Download export
- Verify video quality
- Ensure it captured what you need

---

## 📱 Access Points

| Feature | URL |
|---------|-----|
| **Exports Page** | <http://192.168.51.72:5001/exports> |
| **Events** | <http://192.168.51.72:5001/events> |
| **Review** | <http://192.168.51.72:5001/review> |
| **Recordings** | <http://192.168.51.72:5001/recordings> |

---

## 🔧 Advanced Configuration

### Custom Export Settings

```yaml
record:
  enabled: true
  retain:
    days: 7  # Keep recordings for 7 days
    mode: all  # Keep all recordings (or 'motion' for motion only)
  events:
    retain:
      default: 10  # Keep event recordings for 10 days
      mode: motion
```

### Per-Camera Export Settings

```yaml
cameras:
  Hikvision_Cam:
    record:
      enabled: true
      retain:
        days: 14  # Keep this camera's recordings longer
      events:
        retain:
          default: 30  # Keep events for 30 days
```

---

## ✅ Checklist

- [ ] Understand "No exports found" is normal
- [ ] Know how to create export from Events
- [ ] Know how to create export from Review
- [ ] Created first test export
- [ ] Downloaded export successfully
- [ ] Verified MP4 plays correctly
- [ ] Understand export storage location
- [ ] Know how to delete old exports

---

## 🎓 Common Scenarios

### Scenario 1: Save Knife Detection

1. Knife detected at 3:00 PM
2. Go to Events → Find knife detection
3. Click Export → Set 60 seconds before/after
4. Download → Save as evidence

### Scenario 2: Daily Summary

1. Go to Review → Select today
2. Find interesting moments
3. Export each as separate clip
4. Download all → Create montage

### Scenario 3: Share with Security

1. Find incident in Events
2. Export with context (2 min before/after)
3. Download MP4
4. Email to security team

---

## 🆘 Still Having Issues?

### Check Frigate Logs

```bash
docker logs frigate --tail 100 | findstr -i "export"
```

### Check Storage

```bash
# List recordings
dir D:\sms-vision-ai-surveillance-dev\storage\recordings

# List exports
dir D:\sms-vision-ai-surveillance-dev\storage\exports
```

### Restart Frigate

```bash
docker restart frigate
```

---

## 🎉 You're Ready

Export feature is **working perfectly** - you just need to create your first export!

### Next Steps

1. ✅ Go to Events page
2. ✅ Find an event
3. ✅ Click Export
4. ✅ Download your first clip!

**The "No exports found" message will disappear once you create your first export!** 🚀

---

**Last Updated**: 2026-01-21 16:18  
**Status**: ✅ Export Feature Working  
**Storage**: D:\sms-vision-ai-surveillance-dev\storage\exports\  
**Access**: <http://192.168.51.72:5001/exports>
