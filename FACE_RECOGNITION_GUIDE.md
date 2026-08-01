# 👤 Face Recognition Setup Guide - Your System

## ✅ Current Status

Your Frigate is now configured with:

```yaml
face_recognition:
  enabled: true
  model_size: small  # CPU-optimized
```

**Access**: <http://192.168.51.72:5001/settings> → Face Recognition

---

## 🎯 How It Works

### Step-by-Step Process

1. **Person Detection** → Frigate detects a person first
2. **Face Detection** → Scans the person for a face
3. **Face Recognition** → Matches face against your library
4. **Sub-Label Added** → Name appears under "person" (e.g., "person - John")

---

## 🚀 Quick Start (5 Minutes)

### Step 1: Enable in UI

1. Go to: <http://192.168.51.72:5001/settings>
2. Scroll to **Face Recognition**
3. Toggle **Enabled** to ON
4. Click **Save**

### Step 2: Add Your First Face

1. Go to: <http://192.168.51.72:5001/explore>
2. Click **Face Library** tab
3. Click **Add Face** button
4. Upload 1-5 **front-facing** photos of a person
5. Assign a name (e.g., "Hassan", "Security Guard")

### Step 3: Train the System

1. Go to **Train** tab in Face Library
2. Wait for people to be detected by camera
3. Faces will appear with confidence scores
4. Click faces and assign to correct person
5. System learns and improves!

---

## 📸 Best Practices for Training

### ✅ Good Training Images

- **Front-facing** faces (especially for first 5-10 images)
- **Clear and sharp** - can see facial details
- **Good lighting** - not too dark or bright
- **Different conditions** - day/night, different times
- **Natural expressions** - not extreme angles
- **Score 60-85%** - Lower scores help model learn better

### ❌ Avoid These

- ❌ Blurry or pixelated images
- ❌ Extreme angles (side profile)
- ❌ Sunglasses or hats (initially)
- ❌ Over/under-exposed images
- ❌ Images already scoring 90%+ (already recognized well)
- ❌ Too many similar images at once (max 4-6)

---

## 📊 Training Strategy

### Phase 1: Foundation (5-10 images)

**Goal**: Get front-facing recognition working

1. Upload 1-5 **front-facing** photos via "Add Face"
2. Monitor **Train** tab for new detections
3. Train on **clear, front-facing** images scoring **60-85%**
4. Ignore side angles for now
5. Continue until front-facing images score **90%+** consistently

### Phase 2: Expansion (10-30 images)

**Goal**: Recognize from different angles

1. Start training on **slight angles** (not full side profile)
2. Still choose **clear images** with visible face details
3. Focus on images scoring **70-85%**
4. Add variety: different lighting, times of day
5. Continue until most angles recognized well

### Phase 3: Refinement (30-100 images)

**Goal**: Handle challenging conditions

1. Add images from different cameras/angles
2. Include various lighting conditions
3. Different expressions and poses
4. Keep diversity - don't over-fit similar images

---

## ⚙️ Configuration for Your Setup

### Current Config (Already Applied)

```yaml
face_recognition:
  enabled: true
  model_size: small  # CPU-optimized for your system
```

### Optional Advanced Settings

If you want to fine-tune, add these to your `config/config.yaml`:

```yaml
face_recognition:
  enabled: true
  model_size: small
  
  # Detection settings
  detection_threshold: 0.7  # Lower = more faces detected (0.5-0.9)
  min_area: 500            # Min face size in pixels (300-1000)
  
  # Recognition settings
  unknown_score: 0.8        # Below this = "unknown"
  recognition_threshold: 0.9 # Above this = confident match
  min_faces: 1              # Min recognitions before adding name
  
  # Quality settings
  save_attempts: 100        # Max images saved per person
  blur_confidence_filter: true  # Filter blurry faces
```

---

## 🎓 Understanding Scores

### What the Scores Mean

- **90-100%**: Excellent match, confidently recognized
- **80-89%**: Good match, likely correct
- **70-79%**: Moderate match, may need more training
- **60-69%**: Weak match, definitely needs training
- **Below 60%**: Unknown or very uncertain

### Training Strategy by Score

| Score Range | Action |
|-------------|--------|
| 90-100% | ✅ Already good - don't train |
| 70-89% | ✅ **Best for training** - clear but needs help |
| 50-69% | ⚠️ Only if image is very clear |
| Below 50% | ❌ Skip - likely wrong person or poor image |

---

## 🔍 Troubleshooting

### No Faces Appearing in Train Tab?

**Check these:**

1. **Person detected first?**
   - Go to Events → Check if "person" is being detected
   - Face recognition needs person detection first

2. **Camera resolution too low?**
   - Check your detect stream: Currently 640x480
   - Faces need to be clear enough to see details
   - Consider increasing resolution if faces are small

3. **Detection threshold too high?**
   - Default is 0.7
   - Try lowering to 0.5 in config:

   ```yaml
   face_recognition:
     detection_threshold: 0.5
   ```

4. **Check logs:**

   ```bash
   docker logs frigate | findstr -i "face"
   ```

### Faces Detected But Not Recognized?

1. **Not enough training data**
   - Need at least 5-10 images per person
   - Make sure they're front-facing and clear

2. **Recognition threshold too high**
   - Default is 0.9 (90%)
   - Try lowering to 0.8:

   ```yaml
   face_recognition:
     recognition_threshold: 0.8
   ```

3. **Over-fitting**
   - Too many similar images
   - Delete similar images, keep diverse ones
   - Use "Reprocess" button to re-evaluate

### Wrong Person Identified?

1. **Improve training set**
   - Add more diverse images of correct person
   - Remove poor quality images
   - Use "Reprocess" to re-evaluate

2. **Don't use negative training**
   - Can't tell system "this is NOT John"
   - Instead, improve positive training data

---

## 📱 Using Face Recognition

### In the UI

1. **Events Page**:
   - Filter by person name
   - See "person - Hassan" instead of just "person"

2. **Notifications**:
   - Person names included in alerts
   - "Hassan detected at front door"

3. **Search**:
   - Find all events with specific person
   - Filter timeline by person

### With Your Notification System

Once configured, notifications will include:

```
Subject: 🚨 Person Detected: Hassan

Object: person
Sub-label: Hassan
Camera: Hikvision_Cam
Confidence: 95%
Time: 2026-01-21 16:13:00
```

---

## 🎯 Your Action Plan

### Today (10 minutes)

1. ✅ Face recognition already enabled in config
2. ✅ Restart Frigate (already done)
3. ✅ Open UI: <http://192.168.51.72:5001/settings>
4. ✅ Verify "Face Recognition" shows as enabled
5. ✅ Go to Face Library
6. ✅ Upload 1-5 front-facing photos of yourself
7. ✅ Assign name (e.g., "Hassan")

### This Week

1. Monitor Train tab daily
2. Train on clear, front-facing images (70-85% score)
3. Add 5-10 more images per person
4. Test recognition by walking in front of camera
5. Check Events page for "person - [Name]"

### Ongoing

1. Add new people as they appear
2. Improve training sets with diverse images
3. Remove poor quality images
4. Monitor recognition accuracy
5. Adjust thresholds if needed

---

## 📊 Expected Performance

### With Your Setup (640x480 detect stream)

- **Best results**: 3-10 feet from camera
- **Good results**: Front-facing, well-lit
- **Moderate results**: Slight angles, varying light
- **Poor results**: Side profiles, very far away

### Recommendations

1. **Position camera** to capture faces front-on when possible
2. **Good lighting** is critical - add lights if needed
3. **Consider higher resolution** if faces are small/distant
4. **Be patient** - model improves with more training

---

## 🔧 Advanced Tips

### For Better Accuracy

1. **Use CBR (Constant Bit Rate)** in camera firmware
   - Better image clarity than VBR
   - Check camera settings

2. **Optimize detect stream**:
   - Balance resolution vs. performance
   - 640x480 is good for close-range
   - Consider 1280x720 for wider coverage

3. **Train strategically**:
   - Start with best images
   - Add variety gradually
   - Don't rush - quality over quantity

### Camera-Specific Settings

You can enable/disable per camera:

```yaml
cameras:
  Hikvision_Cam:
    face_recognition:
      enabled: true
      min_area: 500  # Adjust based on camera distance
```

---

## 📖 Quick Reference

### Key URLs

- **Settings**: <http://192.168.51.72:5001/settings>
- **Face Library**: <http://192.168.51.72:5001/explore> → Face Library tab
- **Train Tab**: <http://192.168.51.72:5001/explore> → Train tab
- **Events**: <http://192.168.51.72:5001/events>

### Key Commands

```bash
# Check Frigate logs
docker logs frigate | findstr -i "face"

# Restart Frigate
docker restart frigate

# Check status
docker ps | findstr frigate
```

### Key Config Location

- **File**: `d:\sms-vision-ai-surveillance-dev\config\config.yaml`
- **Section**: `face_recognition:`

---

## ✅ Success Checklist

- [ ] Face recognition enabled in UI
- [ ] First person added to Face Library (1-5 photos)
- [ ] Monitoring Train tab for new faces
- [ ] Training on clear, front-facing images
- [ ] Seeing "person - [Name]" in Events
- [ ] Recognition scores improving over time
- [ ] Multiple people added to library
- [ ] Diverse training sets for each person

---

## 🎉 You're Ready

Face recognition is now active on your system!

**Next Steps:**

1. Open Face Library
2. Add your first person
3. Monitor and train
4. Watch it improve!

**Remember**: Start with 5-10 **front-facing** images, then expand with variety!

---

**Last Updated**: 2026-01-21 16:13  
**Status**: ✅ Face Recognition Enabled  
**Model**: Small (CPU-optimized)  
**Your Email**: <hsabbasi77@gmail.com>
