# Behavior Features — Structure Guide

Short guide to how Frigate’s **behavior features** are wired: intrusion, loitering, and abandoned (AOD).

> Important: these are **not separate AI detection models** (no custom ONNX/YOLO weights).  
> They reuse Frigate’s normal object detector and apply **zone rules + policy** on top.

Full deep dive (loitering): `docs/ENTERPRISE_LOITERING_BUILD.md`

---

## High-level flow

```text
Camera frames
  → Frigate detector (shared YOLO / CPU / etc.)
  → Object tracker
  → Zone / association logic
        • intrusion  = entered restricted zone (fast latch in tracked_object)
        • loitering  = stayed in zone long enough (dwell + LoiteringEngine)
        • abandoned  = bag alone from persons long enough (AbandonedEngine)
  → ReviewSegmentMaintainer (creates review cards)
  → MQTT / WebPush / UI tabs (/intrusion, /loitering, /abandoned)
```

| Feature | Trigger idea | Extra brain |
|---------|--------------|-------------|
| **Intrusion** | Person enters a restricted zone (after N frames) | Rules only (in tracker) |
| **Loitering** | Person stays in zone ≥ `loitering_time` | `LoiteringEngine` (score, cooldown, hours, identity…) |
| **Abandoned (AOD)** | Bag (suitcase/handbag/backpack) alone ≥ `unattended_time` | `AbandonedEngine` (carry IoU, attend distance, cooldown) |

---

## Where things live

### 1) Config (YAML schema)

`frigate/config/camera/zone.py`

```yaml
cameras:
  my_cam:
    zones:
      restricted_area:
        coordinates: "x1,y1,x2,y2,..."
        intrusion:
          enabled: true
          inertia: 3
          objects: [person]
        loitering:
          enabled: true
          loitering_time: 15
          objects: [person]
          cooldown_seconds: 120
      baggage_watch:
        coordinates: "0,0,1,0,1,1,0,1"
        abandoned:
          enabled: true
          bag_objects: [suitcase, handbag, backpack]
          person_objects: [person]
          distance_threshold: 100
          unattended_time: 5
          cooldown_seconds: 120
          min_bag_score: 0.5
```

Also track bag labels globally (or per camera):

```yaml
objects:
  track: [person, suitcase, handbag, backpack]
```

UI config types / zone editor:

- `web/src/types/frigateConfig.ts`
- `web/src/components/settings/ZoneEditPane.tsx`

### 2) Runtime logic

| Piece | Path |
|-------|------|
| Zone membership, intrusion latch, loitering dwell | `frigate/track/tracked_object.py` |
| Loitering policy | `frigate/behavior/loitering/engine.py` |
| Abandoned bag–person association | `frigate/behavior/abandoned/engine.py` |
| Review cards / severities / publish | `frigate/review/maintainer.py` |
| Severity enum | `frigate/review/types.py` |
| Timeline event types | `frigate/timeline.py` |

Intrusion has **no** `frigate/behavior/intrusion/` package — it lives in the tracker + review maintainer.  
Abandoned is evaluated in `ActiveObjects` (second pass over bag + person tracks), not only inside a single track’s zone loop.

### 3) API / notify

| Piece | Path |
|-------|------|
| Review queries / counts (`total_abandoned`, …) | `frigate/api/review.py` |
| Loitering stats API | `frigate/api/loitering.py` |
| WebPush routing (`/abandoned?id=…`) | `frigate/comms/webpush.py` |

### 4) Frontend

| Piece | Path |
|-------|------|
| Routes `/intrusion`, `/loitering`, `/abandoned` | `web/src/App.tsx`, `web/src/hooks/use-navigation.ts` |
| Tabs + counts | `web/src/pages/Events.tsx`, `web/src/views/events/EventView.tsx` |
| Severity types | `web/src/types/review.ts`, `web/src/types/timeline.ts` |
| Colors / helpers | `web/src/utils/reviewSeverityUtil.ts` |
| Loitering analytics strip | `web/src/components/overlay/LoiteringAnalyticsStrip.tsx` |

---

## How the three features differ

```text
INTRUSION (simple)
  zone.intrusion.enabled
    → person inside polygon for `inertia` frames
    → latch zone_intrusion_latched
    → ReviewSegment severity = "intrusion"
    → UI tab Intrusion

LOITERING (richer)
  zone.loitering.enabled
    → person inside zone, start dwell timer
    → dwell >= loitering_time (+ grace)
    → LoiteringEngine.evaluate(...)  # accept / reject / risk
    → ReviewSegment severity = "loitering"
    → UI tab Loitering (+ analytics)

ABANDONED / AOD (association + time)
  objects.track includes suitcase|handbag|backpack
  zone.abandoned.enabled
    → bag centroid in zone
    → carried if IoU with person > carry_iou (or center in person box)
    → else attended if nearest person feet→bag distance ≤ threshold
    → else alone timer; after unattended_time → AbandonedEngine accept
    → ReviewSegment severity = "abandoned"
    → UI tab Abandoned
```

All three can fire as parallel review lanes. Shared detector — no second model file.  
`AOD/` remains the reference prototype; production path is inside Frigate.

---

## Adding another behavior feature (checklist)

Same pattern as intrusion / loitering / abandoned.

### A. Decide the type

1. **Rule-only** (like intrusion) — zone entry / geometry / speed / count  
2. **Rule + policy engine** (like loitering / abandoned) — dwell, scoring, association, cooldown  
3. **True new ML model** — only if you need a new class/detector. Most “behavior” features do **not** need this.

### B. Backend touch-points (minimum)

1. **`frigate/config/camera/zone.py`** — nested config under `ZoneConfig`  
2. **`frigate/track/tracked_object.py`** and/or **`frigate/review/maintainer.py`** — detect condition  
3. Optional **`frigate/behavior/<feature>/engine.py`**  
4. **`frigate/review/types.py`** — new `SeverityEnum`  
5. **`frigate/review/maintainer.py`** — categorize → lane → metadata → publish  
6. **`frigate/timeline.py`** — lifecycle `class_type`  
7. **`frigate/api/review.py`** (+ optional stats API)  
8. **`frigate/comms/webpush.py`** — notification URL

### C. Frontend touch-points (minimum)

1. `frigateConfig.ts` + `ZoneEditPane.tsx`  
2. `review.ts` + `timeline.ts`  
3. `App.tsx` + navigation — route `/<feature>`  
4. `EventView.tsx` / `Events.tsx` — strict tab (do not merge into Alerts)  
5. `reviewSeverityUtil.ts` — color  

### D. Verify

- Zone drawn / config reload  
- Event appears only under the new tab  
- MQTT review payload has new severity  
- WebPush links to `/<feature>?id=...`  
- Unit tests (see `frigate/test/test_loitering_engine.py`, `frigate/test/test_abandoned_engine.py`)

---

## Quick map

| Layer | Intrusion | Loitering | Abandoned (AOD) |
|-------|-----------|-----------|-----------------|
| Zone YAML | `zone.intrusion` | `zone.loitering` | `zone.abandoned` |
| Tracker state | latch in `tracked_object.py` | dwell + confirm | zone filter + bag tracks |
| Policy engine | — | `behavior/loitering/` | `behavior/abandoned/` |
| Review severity | `intrusion` | `loitering` | `abandoned` |
| UI route/tab | `/intrusion` | `/loitering` | `/abandoned` |
| ML weights | none (shared detector) | none | none (COCO bag classes) |

---

## Do / Don’t

- **Do** reuse tracked labels (`person`, COCO bags, etc.) and zones.  
- **Do** keep a dedicated review severity + UI tab (strict routing).  
- **Don’t** run `AOD/bag_detect.py`, Ultralytics, or Deep SORT beside Frigate.  
- **Don’t** mix abandoned / intrusion / loitering into the generic Alerts tab.
