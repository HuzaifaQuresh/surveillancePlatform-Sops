# Enterprise Loitering & Strict Alert Routing — Complete Build Document

**Project:** SMS Vision AI / Frigate (`surveillance-ok`)  
**Stack:** Frigate 0.17 + React UI + MQTT + Docker  
**Primary test camera:** `dahua_cam5` · zone `outside_cam`  
**UI:** http://127.0.0.1:5000  
**Document date:** 22 Jul 2026  

This document explains **every major step** taken to design, implement, debug, and validate **strict Intrusion / Loitering / Object Alerts routing** and the **Enterprise Loitering Engine**, including why review snapshots were blank and how bbox overlays were added.

---

## Table of contents

1. [Business goal](#1-business-goal)
2. [Starting architecture (what Frigate already did)](#2-starting-architecture-what-frigate-already-did)
3. [Phase A — Decouple Intrusion vs Loitering in zone config](#3-phase-a--decouple-intrusion-vs-loitering-in-zone-config)
4. [Phase B — Strict alert routing (no merged “All Alerts”)](#4-phase-b--strict-alert-routing-no-merged-all-alerts)
5. [Phase C — Hybrid Enterprise Loitering Engine](#5-phase-c--hybrid-enterprise-loitering-engine)
6. [Phase D — Engine features (grace, cooldown, after-hours, identity, adaptive)](#6-phase-d--engine-features-grace-cooldown-after-hours-identity-adaptive)
7. [Phase E — Stats API, WebPush badges, analytics UI](#7-phase-e--stats-api-webpush-badges-analytics-ui)
8. [Phase F — Making loitering actually fire on dahua_cam5](#8-phase-f--making-loitering-actually-fire-on-dahua_cam5)
9. [Phase G — Snapshots / videos in UI + bbox overlays](#9-phase-g--snapshots--videos-in-ui--bbox-overlays)
10. [End-to-end data flow (current)](#10-end-to-end-data-flow-current)
11. [Key files map](#11-key-files-map)
12. [Ops / deploy checklist](#12-ops--deploy-checklist)
13. [Evidence & validation](#13-evidence--validation)
14. [Known gaps / next options](#14-known-gaps--next-options)

---

## 1. Business goal

Operators need three **separate** security products in one NVR UI:

| Product | Meaning | Where it must appear |
|--------|---------|----------------------|
| **Object Alerts** | Generic important objects (person, knife, etc.) per camera review rules | Object Alerts tab only |
| **Intrusion** | Person (or configured object) enters a restricted zone **immediately** | Intrusion tab only |
| **Loitering** | Person **stays** in a zone longer than policy (dwell + risk engine) | Loitering tab only |

Hard rules:

- Intrusion events must **never** land in Object Alerts or Loitering.
- Loitering events must **never** land in Object Alerts or Intrusion.
- Priority when multiple categories apply on the same frame:  
  **`intrusion > loitering > alert > detection`**

Additionally, loitering must be **enterprise-grade**:

- Not a simple “seconds in zone” boolean.
- Risk score, alert levels (`info` / `elevated` / `critical`).
- Grace / cooldown / after-hours / identity allow-deny / adaptive busy zones.
- Operator-visible evidence: **snapshot with bounding boxes**, not a blank or plain crop.

---

## 2. Starting architecture (what Frigate already did)

Frigate’s native pipeline:

```
Camera RTSP
    → ffmpeg decode
    → object detector (YOLO / etc.)
    → object tracker (TrackedObject)
    → zone membership (point-in-polygon)
    → ReviewSegmentMaintainer (creates review cards)
    → SQLite (reviewsegment) + MQTT + Web UI
```

Important concepts:

- **Zone:** polygon on a camera frame. Objects “in zone” when a chosen point of the bbox is inside the polygon.
- **Review segment:** a time window of interesting activity shown as a card (thumb + clip).
- **Severity:** originally mainly `alert` / `detection` / `significant_motion`. We extended with `intrusion` and `loitering`.

Legacy problem: intrusion and loitering were either missing, merged into “alerts”, or implemented as a separate side service (`loitering_service.py`) that did not own the Frigate review pipeline cleanly.

---

## 3. Phase A — Decouple Intrusion vs Loitering in zone config

### Step A1 — Split zone config models

**File:** `frigate/config/camera/zone.py`

Each zone now has nested, independent modules:

```yaml
cameras:
  dahua_cam5:
    zones:
      outside_cam:
        coordinates: "..."
        intrusion:
          enabled: false   # immediate entry alert
          objects: [person]
          inertia: 3
        loitering:
          enabled: true    # dwell + engine
          objects: [person]
          loitering_time: 15   # (test often used 5s)
          grace_seconds: 5
          cooldown_seconds: 120
          # ... risk / identity / adaptive fields
```

Classes:

- `IntrusionConfig` — immediate restricted-area entry.
- `LoiteringConfig` — dwell threshold + enterprise policy knobs.
- `ZoneConfig` — polygon + both nested configs (root-level legacy keys kept for backward compatibility).

### Step A2 — Zone editor UI

**File:** `web/src/components/settings/ZoneEditPane.tsx`

Operators can enable Intrusion and Loitering **separately** on the same zone, with separate object lists and timers. Saving updates camera config (live update topics + restart when required).

### Step A3 — Live zone updates keep contours

**File:** `frigate/config/camera/updater.py`

When zones are updated at runtime, contours must be regenerated (`generate_contour`). Without this, the polygon exists in YAML/JSON but point-in-polygon tests fail silently.

---

## 4. Phase B — Strict alert routing (no merged “All Alerts”)

### Problem

UI had an “All Alerts” (or merged) behavior that mixed intrusion + loitering + generic alerts into one feed. That breaks SOC workflows and counting.

### Step B1 — Backend severity priority

**File:** `frigate/review/maintainer.py`

When creating/updating a review segment:

1. If intrusion activity present → severity = `intrusion`
2. Else if verified loitering present → severity = `loitering`
3. Else if alert labels → severity = `alert`
4. Else detection / motion paths as before

Also:

- Pending loitering candidates must **not** leak into Object Alerts while waiting for dwell.
- Loitering cooldown must not kill an **already open** loitering review segment mid-event.

### Step B2 — Frontend tab routing

**Files:**

- `web/src/types/review.ts` — `getAlertDashboardItems()`
- `web/src/pages/Events.tsx`
- `web/src/views/events/EventView.tsx`

Behavior:

| Sub-tab | Shows |
|---------|--------|
| Object Alerts | `severity === "alert"` only |
| Intrusion | `severity === "intrusion"` only |
| Loitering | `severity === "loitering"` only |

`"all"` remains only as a **legacy URL alias** of Object Alerts (not a merge).

Dedicated routes also exist conceptually: `/loitering`, `/intrusion` map onto the correct sub-tab.

### Step B3 — Counts

Review summary API fields used by the UI:

- `total_alert` / `reviewed_alert`
- `total_intrusion` / `reviewed_intrusion`
- `total_loitering` / `reviewed_loitering`

Tab badges use these so Object Alerts never inflate with loitering counts.

---

## 5. Phase C — Hybrid Enterprise Loitering Engine

### Design principle

**Frigate perception stays in Frigate.**  
**Policy / verification lives in a dedicated engine.**

```
Tracker dwell (candidate)
        ↓
ActiveObjects categorization
        ↓
LoiteringEngine.verify(...)  → LoiteringVerdict
        ↓
if accepted → ReviewSegment severity=loitering + metadata
```

### Step C1 — Engine module

**Files:**

- `frigate/behavior/loitering/engine.py`
- `frigate/behavior/loitering/__init__.py`
- `frigate/test/test_loitering_engine.py`

Core type: `LoiteringVerdict`

| Field | Purpose |
|-------|---------|
| `accepted` | Whether to create/keep a loitering review |
| `zone` | Zone name |
| `dwell_seconds` | Measured dwell |
| `risk_score` | 0–1-ish composite risk |
| `alert_level` | `info` / `elevated` / `critical` |
| `reason_codes` | Human-readable why accepted/rejected |
| `after_hours` | Outside business hours |
| `identity` | Face `sub_label` or `unknown` |
| `adaptive_busy` | Zone under alert pressure |

`to_metadata()` stores this on `ReviewSegment.data.metadata` for UI chips and analytics.

### Step C2 — Deprecate standalone primary path

`loitering_service.py` / `start_loitering.bat` remain historical/side tooling.  
**Primary production path is Frigate review + `LoiteringEngine`.**

---

## 6. Phase D — Engine features (grace, cooldown, after-hours, identity, adaptive)

Configured under `zone.loitering` in `zone.py`:

### Dwell + grace

- Object must remain in zone for `loitering_time` seconds.
- `grace_seconds` tolerates brief tracker dropouts outside the polygon before dwell resets.

### Cooldown

- `cooldown_seconds` suppresses repeat alerts for same `camera|zone|identity`.
- Prevents alert storms when someone stands still for minutes.

### After-hours

- `business_hours_start` / `business_hours_end`
- `after_hours_boost` increases risk outside hours.

### Risk scoring (simplified)

Risk blends:

- dwell beyond threshold
- zone weight (`zone_weight`)
- after-hours boost
- identity deny/unknown boost
- walk-through rejection via `max_displacement_ratio` / `min_path_points`

Levels roughly map to UI:

- **info** — low risk
- **elevated** — actionable (validated test events ~76% risk)
- **critical** — high risk / deny-list / severe policy

### Identity (Phase 5)

When face recognition supplies `sub_label`:

- `allow_identities` — suppress or downgrade (`allow_mode`)
- `deny_identities` — watchlist boost
- `unknown_boost` — raise risk for unrecognized people

### Adaptive busy (Phase 6)

When many accepts occur in a lookback window:

- mark zone busy
- optionally suppress `info` while busy
- scale cooldown by `adaptive_cooldown_scale`

---

## 7. Phase E — Stats API, WebPush badges, analytics UI

### Step E1 — Stats API

**File:** `frigate/api/loitering.py`  
**Endpoint:** `GET /api/loitering/stats?hours=24`

Aggregates verified loitering reviews:

- totals by level (`info` / `elevated` / `critical`)
- avg risk / avg dwell
- after-hours count
- hot cameras / hot zones
- hourly histogram
- recent events list

### Step E2 — Analytics strip

**File:** `web/src/components/overlay/LoiteringAnalyticsStrip.tsx`

Shown when Loitering sub-tab is selected. This is what displayed:

- Loitering · last 24h → **2**
- elevated **2**, etc.
- Hot cameras → `dahua_cam5` · Zones `outside_cam (2)`

**Important:** analytics can show **2** while the review grid shows **1** if one segment is already reviewed and “Show Reviewed” is off, or if time filters differ.

### Step E3 — WebPush / badges

**File:** `frigate/comms/webpush.py` (and related review publish paths)

Loitering reviews publish with severity metadata so notification badges can distinguish loitering vs intrusion vs alert.

---

## 8. Phase F — Making loitering actually fire on dahua_cam5

Even with correct architecture, live tests initially produced **zero** loitering reviews. These were the real bugs and fixes.

### Bug F1 — Detect disabled / FPS 0

`dahua_cam5` had detection effectively off → no tracked people → no dwell.

**Fix:** re-enable detect via config/API; confirm `camera_fps` / `detection_fps` non-zero.

### Bug F2 — Dwell counted wrong for sitting people

Dwell was incremented per tracker update tick. Stationary people often don’t get frequent updates → dwell never finished.

**Fix (`tracked_object.py`):** wall-clock dwell using `zone_loitering_start` + elapsed seconds.

### Bug F3 — Stationary objects skipped in ActiveObjects

Stationary objects lag `frame_time`; maintainer skipped them as “not in this frame”.

**Fix (`maintainer.py`):** loitering candidates (pending or completed zone membership) are evaluated even when `frame_time` lags.

### Bug F4 — Zone point test too strict

Only bottom-center of bbox counted as “in zone”. Tall standing people near edges failed.

**Fix:** for loitering, accept **centroid OR bottom-center** in zone.

### Bug F5 — Review process ignored live zone updates

Tracker got new zones; review process did not subscribe to zone updates → stale polygons / flags.

**Fix:** review maintainer subscribes to `CameraConfigUpdateEnum.zones`.

### Validation

Real events on `dahua_cam5`, e.g.:

- `1784698190.589939-1dgxf5`
- zone `outside_cam`
- level **elevated**
- risk ~**0.76**
- dwell ~**5s** (test threshold)

Evidence exported under:

`test_evidence/dahua_cam5/`  
(and clips under `test_evidence/dahua_cam5/videos/`)

---

## 9. Phase G — Snapshots / videos in UI + bbox overlays

### Symptom (your screenshot)

Analytics strip correct (**2 elevated**, hot cam `dahua_cam5`), but main grid looked empty / plain grey — no useful snapshot, no boxes.

### Root cause analysis (step by step)

#### G1 — Do review rows exist?

Yes. `/api/review` returned loitering segments with `thumb_path` like:

```text
/media/frigate/clips/review/thumb-dahua_cam5-1784698190.589939-1dgxf5.webp
```

#### G2 — Does the UI request the right URL?

UI maps:

```text
apiHost + thumb_path.replace("/media/frigate/", "")
→ http://127.0.0.1:5000/clips/review/thumb-....webp
```

#### G3 — Does nginx serve webp correctly?

Initially **no**: `/clips/*.webp` returned `Content-Type: application/octet-stream`.  
Browsers often fail to paint that as an image → **blank/grey card**.

**Fix:** add `image/webp webp;` to nginx MIME types  
(`docker/main/rootfs/usr/local/nginx/conf/nginx.conf`, and live container `nginx -s reload`).

After fix: `Content-Type: image/webp`, HTTP 200.

#### G4 — Why were images “plain” even when they loaded?

Review thumbs were generated as **raw crops** of the frame.  
`PendingReviewSegment.update_frame` never drew detection boxes.

So operators saw a silhouette with **no proof of loitering**.

### Fix G5 — Annotate review frames at write time

**File:** `frigate/review/maintainer.py`

Added `_annotate_review_frame()` which draws on the BGR frame **before** crop/resize:

1. Zone polygon outline (amber for loitering, red for intrusion)
2. Person bbox + label (`PERSON · elevated · 5s · score`)
3. Top banner: `LOITERING · ELEVATED · outside_cam`

Called from:

- `update_frame(...)` — normal path when objects exist
- `save_full_frame(..., objects=...)` — fallback full-frame path

Also hardened object handling for both **dicts** and `TrackedObject` instances.

If no usable boxes / no 16:9 crop → fall back to annotated full frame (never silently skip thumb).

### Fix G6 — Regenerate old thumbs

New code only annotates **future** events. Existing thumbs stayed plain.

**Script:** `scripts/regen_loitering_thumbs.py`  
Run inside container:

```bash
docker cp scripts/regen_loitering_thumbs.py frigate:/tmp/
docker exec frigate python3 /tmp/regen_loitering_thumbs.py
```

Writes annotated `.webp` + `.jpg` twins under `/media/frigate/clips/review/`  
(host mount: `./debug/clips/review/`).

### Fix G7 — UI ribbon + cache bust + jpg fallback

**File:** `web/src/components/player/PreviewThumbnailPlayer.tsx`

- Amber ribbon: `Loitering · elevated · outside_cam · 5s`
- Query cache-bust: `?t=<thumb_time|start_time>`
- `onError` fallback `.webp` → `.jpg`
- `ReviewData.thumb_time` typed in `web/src/types/review.ts`

### Fix G8 — Rebuild & restart

```powershell
cd web
$env:NODE_OPTIONS="--max-old-space-size=4096"
npm run build          # outputs to web/dist (mounted into container)

docker restart frigate # reload maintainer.py live mount
```

### Result

Annotated evidence example:

`test_evidence/dahua_cam5/annotated_thumb_1dgxf5.jpg`

Shows:

- amber top banner **LOITERING · ELEVATED · outside_cam**
- thick amber bbox around the person

### Clarification: snapshot vs playback video

| Surface | Overlays today |
|---------|----------------|
| Review **card thumbnail** | Yes — banner + bbox + zone |
| Click-through **recording playback** | No — raw recorded video |

Burning boxes into MP4 would require a separate encode/overlay pipeline (optional future work).

---

## 10. End-to-end data flow (current)

```text
┌────────────────────┐
│  dahua_cam5 RTSP   │
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ Detect + Track     │  TrackedObject wall-clock zone dwell
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ ActiveObjects      │  categorize: intrusion / loitering / alert / detection
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ LoiteringEngine    │  accept/reject + risk + metadata + cooldown
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ ReviewSegment      │  severity=loitering, thumb annotated, MQTT/WebPush
└─────────┬──────────┘
          ▼
┌────────────────────┐
│ UI Loitering tab   │  analytics strip + annotated cards (strict routing)
└────────────────────┘
```

Priority gate when multiple categories present:

```text
intrusion  >  loitering  >  alert  >  detection
```

---

## 11. Key files map

| Area | Path |
|------|------|
| Zone intrusion/loitering config | `frigate/config/camera/zone.py` |
| Zone live updates / contours | `frigate/config/camera/updater.py` |
| Dwell / zone point logic | `frigate/track/tracked_object.py` |
| Review routing + thumb annotate | `frigate/review/maintainer.py` |
| Loitering engine | `frigate/behavior/loitering/engine.py` |
| Stats API | `frigate/api/loitering.py` |
| WebPush | `frigate/comms/webpush.py` |
| Nginx webp MIME | `docker/main/rootfs/usr/local/nginx/conf/nginx.conf` |
| Zone editor UI | `web/src/components/settings/ZoneEditPane.tsx` |
| Alert tab routing | `web/src/types/review.ts`, `web/src/pages/Events.tsx`, `web/src/views/events/EventView.tsx` |
| Analytics strip | `web/src/components/overlay/LoiteringAnalyticsStrip.tsx` |
| Thumb player ribbon | `web/src/components/player/PreviewThumbnailPlayer.tsx` |
| Regen old thumbs | `scripts/regen_loitering_thumbs.py` |
| Thumb health check | `scripts/_check_thumbs.py` |
| Engine unit tests | `frigate/test/test_loitering_engine.py` |
| Docker mounts | `docker-compose.yml` (`./frigate` → code, `./web/dist` → UI, `./debug` → media) |

---

## 12. Ops / deploy checklist

### Daily / after code change

1. Edit Python under `./frigate` (live-mounted) → **restart Frigate** to reload review process.
2. Edit React under `./web/src` → `npm run build` so `./web/dist` updates (mounted).
3. Hard-refresh browser: **Ctrl+Shift+R**.

### Camera / zone checklist for loitering

- [ ] Camera online, RTSP reachable  
- [ ] `detect.enabled: true`  
- [ ] Zone polygon covers the standing area  
- [ ] `loitering.enabled: true`, objects include `person`  
- [ ] Production `loitering_time` typically **15–30s** (5s is for lab tests)  
- [ ] Intrusion can stay **off** on the same zone if you only want dwell alerts  

### Docker recovery (Windows)

If Docker hangs:

```powershell
# last resort recovery
wsl --shutdown
# relaunch Docker Desktop, then:
docker compose up -d
```

### Regenerate annotated thumbs after old plain events

```powershell
docker cp D:\surveillance-ok\scripts\regen_loitering_thumbs.py frigate:/tmp/
docker exec frigate python3 /tmp/regen_loitering_thumbs.py
```

### Verify serving

```powershell
python D:\surveillance-ok\scripts\_check_thumbs.py
# expect: content-type image/webp, banner_mean amber-ish, loitering rows present
```

---

## 13. Evidence & validation

| Check | Expected |
|-------|----------|
| `/api/loitering/stats?hours=24` | totals, hot cameras, hourly bars |
| `/api/review?severity=loitering` | segments with `thumb_path` |
| `/clips/review/thumb-....webp` | HTTP 200, `image/webp` |
| Loitering tab card | image visible + amber ribbon + bbox in image |
| Object Alerts tab | **no** loitering segments mixed in |
| Intrusion tab | only intrusion severity |

Proof artifacts:

- `test_evidence/dahua_cam5/*.json` — event / proof metadata  
- `test_evidence/dahua_cam5/annotated_thumb_1dgxf5.jpg` — annotated snapshot  
- `test_evidence/dahua_cam5/videos/` — raw review/event clips  

Validated sample event:

- ID: `1784698190.589939-1dgxf5`  
- Camera: `dahua_cam5`  
- Zone: `outside_cam`  
- Level: elevated · risk ~76% · dwell ~5s  

---

## 14. Known gaps / next options

1. **Playback video overlays** — card thumbs are annotated; click-through MP4 is still plain recording. Optional: FFmpeg drawtext/overlay encode or client-side canvas overlay using event bbox timeline.
2. **Nginx MIME in image rebuild** — live `sed`/reload works until container recreate; ensure Dockerfile/nginx.conf ships `image/webp` permanently.
3. **Stats vs grid count mismatch** — expected when “Show Reviewed” is off or filters differ; document for operators.
4. **Production timers** — restore `loitering_time` from test 5s to site policy (15–30s+).
5. **Identity policy** — enable per zone only where face library is reliable.

---

## Appendix A — Severity enum (product language)

| Severity | Operator language | Engine |
|----------|-------------------|--------|
| `alert` | Object Alerts | Frigate review labels |
| `intrusion` | Intrusion | Zone intrusion module |
| `loitering` | Loitering | Dwell + `LoiteringEngine` |
| `detection` | Detections | Lower priority review |
| `significant_motion` | Motion | Motion-only path |

---

## Appendix B — Why this architecture (architect notes)

- **Perception vs policy separation** keeps YOLO/tracker stable while SOC rules evolve in `LoiteringEngine`.
- **Strict routing** prevents alert fatigue and mis-triage in multi-site command centers.
- **Annotated thumbs** are the fastest operator signal; raw video remains forensic truth.
- **Wall-clock dwell** is mandatory for industrial sites where people stand/sit for long periods (desks, gates, loading bays).

---

*End of document. For platform-wide NVR/notification overview see also `MASTER_DOCUMENTATION.md`.*
