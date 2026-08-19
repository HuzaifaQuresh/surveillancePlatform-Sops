"""Maintain review segments in db."""

import copy
import datetime
import json
import logging
import os
import random
import string
import sys
import threading
from multiprocessing.synchronize import Event as MpEvent
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from frigate.behavior.abandoned import AbandonedEngine, AbandonedVerdict
from frigate.behavior.loitering import LoiteringEngine, LoiteringVerdict
from frigate.behavior.sop_router import SOPDecision, get_sop_router
from frigate.behavior.theft import TheftEngine, TheftVerdict
from frigate.comms.detections_updater import DetectionSubscriber, DetectionTypeEnum
from frigate.comms.inter_process import InterProcessRequestor
from frigate.comms.review_updater import ReviewDataPublisher
from frigate.config import CameraConfig, FrigateConfig
from frigate.config.camera.updater import (
    CameraConfigUpdateEnum,
    CameraConfigUpdateSubscriber,
)
from frigate.const import (
    CLEAR_ONGOING_REVIEW_SEGMENTS,
    CLIPS_DIR,
    UPSERT_REVIEW_SEGMENT,
)
from frigate.models import ReviewSegment, Timeline
from frigate.review.types import SeverityEnum
from frigate.track.object_processing import ManualEventState, TrackedObject
from frigate.util.builtin import to_relative_box
from frigate.util.image import (
    SharedMemoryFrameManager,
    calculate_16_9_crop,
    draw_box_with_label,
)

logger = logging.getLogger(__name__)


THUMB_HEIGHT = 180
THUMB_WIDTH = 320


class PendingReviewSegment:
    def __init__(
        self,
        camera: str,
        frame_time: float,
        severity: SeverityEnum,
        detections: dict[str, str],
        sub_labels: dict[str, str],
        zones: list[str],
        audio: set[str],
        metadata: dict[str, Any] | None = None,
    ):
        rand_id = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
        self.id = f"{frame_time}-{rand_id}"
        self.camera = camera
        self.start_time = frame_time
        self.severity = severity
        self.detections = detections
        self.sub_labels = sub_labels
        self.zones = zones
        self.audio = audio
        self.metadata = metadata
        self.thumb_time: float | None = None
        self.last_alert_time: float | None = None
        self.last_intrusion_time: float | None = None
        self.last_loitering_time: float | None = None
        self.last_abandoned_time: float | None = None
        self.last_theft_time: float | None = None
        self.last_detection_time: float = frame_time

        if severity == SeverityEnum.alert:
            self.last_alert_time = frame_time
        elif severity == SeverityEnum.intrusion:
            self.last_intrusion_time = frame_time
        elif severity == SeverityEnum.loitering:
            self.last_loitering_time = frame_time
        elif severity == SeverityEnum.abandoned:
            self.last_abandoned_time = frame_time
        elif severity == SeverityEnum.theft:
            self.last_theft_time = frame_time

        # thumbnail
        self._frame = np.zeros((THUMB_HEIGHT * 3 // 2, THUMB_WIDTH), np.uint8)
        self.has_frame = False
        self.frame_active_count = 0
        self.frame_path = os.path.join(
            CLIPS_DIR, f"review/thumb-{self.camera}-{self.id}.webp"
        )

    def update_frame(
        self, camera_config: CameraConfig, frame, objects: list[TrackedObject]
    ):
        min_x = camera_config.frame_shape[1]
        min_y = camera_config.frame_shape[0]
        max_x = 0
        max_y = 0

        # find bounds for all boxes
        for o in objects:
            if isinstance(o, dict):
                box = o.get("box")
            else:
                data = getattr(o, "obj_data", None) or {}
                box = data.get("box") if isinstance(data, dict) else None
                if box is None and hasattr(o, "to_dict"):
                    try:
                        box = o.to_dict().get("box")
                    except Exception:
                        box = None
            if not box or len(box) < 4:
                continue
            min_x = min(box[0], min_x)
            min_y = min(box[1], min_y)
            max_x = max(box[2], max_x)
            max_y = max(box[3], max_y)

        # no usable boxes → fall back to full annotated frame
        if max_x <= min_x or max_y <= min_y:
            self.save_full_frame(camera_config, frame, objects)
            return

        region = calculate_16_9_crop(
            camera_config.frame_shape, min_x, min_y, max_x, max_y
        )

        # could not find suitable 16:9 region
        if not region:
            self.save_full_frame(camera_config, frame, objects)
            return

        self.frame_active_count = len(objects)
        color_frame = cv2.cvtColor(frame, cv2.COLOR_YUV2BGR_I420)

        # Draw detection boxes + severity banner BEFORE crop so operators can
        # clearly see loitering / intrusion subjects in review thumbnails.
        self._annotate_review_frame(color_frame, camera_config, objects)

        color_frame = color_frame[region[1] : region[3], region[0] : region[2]]
        width = int(THUMB_HEIGHT * color_frame.shape[1] / color_frame.shape[0])
        self._frame = cv2.resize(
            color_frame, dsize=(width, THUMB_HEIGHT), interpolation=cv2.INTER_AREA
        )

        if self._frame is not None:
            self.thumb_time = datetime.datetime.now().timestamp()
            self.has_frame = True
            cv2.imwrite(
                self.frame_path, self._frame, [int(cv2.IMWRITE_WEBP_QUALITY), 80]
            )

    def save_full_frame(
        self,
        camera_config: CameraConfig,
        frame,
        objects: list[TrackedObject] | None = None,
    ):
        color_frame = cv2.cvtColor(frame, cv2.COLOR_YUV2BGR_I420)
        if objects:
            self._annotate_review_frame(color_frame, camera_config, objects)
        width = int(THUMB_HEIGHT * color_frame.shape[1] / color_frame.shape[0])
        self._frame = cv2.resize(
            color_frame, dsize=(width, THUMB_HEIGHT), interpolation=cv2.INTER_AREA
        )

        if self._frame is not None:
            self.has_frame = True
            cv2.imwrite(
                self.frame_path, self._frame, [int(cv2.IMWRITE_WEBP_QUALITY), 80]
            )

    def _annotate_review_frame(
        self,
        color_frame: np.ndarray,
        camera_config: CameraConfig,
        objects: list[TrackedObject],
    ) -> None:
        """Draw boxes, zone outlines, and a severity banner onto a BGR frame."""
        # Severity colors (BGR)
        if self.severity == SeverityEnum.loitering:
            box_color = (40, 180, 255)  # amber
            banner = "LOITERING"
        elif self.severity == SeverityEnum.intrusion:
            box_color = (60, 60, 220)  # red
            banner = "INTRUSION"
        elif self.severity == SeverityEnum.abandoned:
            box_color = (0, 0, 220)  # bright red
            banner = "ABANDONED"
        elif self.severity == SeverityEnum.theft:
            box_color = (0, 140, 255)  # orange-amber
            banner = "THEFT"
        elif self.severity == SeverityEnum.alert:
            box_color = (0, 165, 255)  # orange
            banner = "ALERT"
        else:
            box_color = (180, 180, 180)
            banner = "DETECTION"

        # Draw active loitering / intrusion zones lightly
        for zone_name in self.zones:
            zone = camera_config.zones.get(zone_name)
            if zone is None:
                continue
            try:
                contour = zone.contour
                if contour is not None and len(contour) >= 3:
                    cv2.polylines(
                        color_frame, [contour], True, box_color, 2, cv2.LINE_AA
                    )
            except Exception:
                pass

        level = None
        if isinstance(self.metadata, dict):
            level = self.metadata.get("alert_level")
            identity = self.metadata.get("identity")
            dwell = self.metadata.get("dwell_seconds")
        else:
            identity = None
            dwell = None

        for o in objects:
            # ActiveObjects / detection pipeline may pass plain dicts OR
            # TrackedObject instances depending on call site.
            if isinstance(o, dict):
                box = o.get("box")
                label = str(o.get("label") or "object")
                sub = o.get("sub_label")
                score = o.get("score")
            else:
                data = getattr(o, "obj_data", None) or {}
                box = data.get("box") if isinstance(data, dict) else None
                if box is None and hasattr(o, "to_dict"):
                    try:
                        data = o.to_dict()
                        box = data.get("box")
                    except Exception:
                        data = {}
                label = str((data or {}).get("label") or "object")
                sub = (data or {}).get("sub_label")
                score = (data or {}).get("score")

            if not box or len(box) < 4:
                continue
            x1, y1, x2, y2 = [int(v) for v in box[:4]]
            widen = bool(
                isinstance(self.metadata, dict) and self.metadata.get("widen_bbox")
            )
            if widen:
                pad_x = max(8, int((x2 - x1) * 0.12))
                pad_y = max(8, int((y2 - y1) * 0.12))
                x1 = max(0, x1 - pad_x)
                y1 = max(0, y1 - pad_y)
                x2 = x2 + pad_x
                y2 = y2 + pad_y
            if isinstance(sub, (list, tuple)) and sub:
                name = str(sub[0])
            elif isinstance(sub, str) and sub:
                name = sub
            else:
                name = identity if identity and identity != "unknown" else None

            info_parts = []
            if name:
                info_parts.append(name)
            if self.severity == SeverityEnum.loitering:
                info_parts.append(level or "loitering")
                if dwell is not None:
                    info_parts.append(f"{int(dwell)}s")
            if self.severity == SeverityEnum.abandoned:
                alone = (
                    self.metadata.get("alone_seconds")
                    if isinstance(self.metadata, dict)
                    else None
                )
                info_parts.append("abandoned")
                if alone is not None:
                    info_parts.append(f"{int(alone)}s")
            if score is not None:
                try:
                    info_parts.append(f"{float(score):.0%}")
                except (TypeError, ValueError):
                    pass

            draw_box_with_label(
                color_frame,
                x1,
                y1,
                x2,
                y2,
                label.upper() if self.severity != SeverityEnum.loitering else "PERSON",
                " · ".join(info_parts) if info_parts else banner,
                thickness=6 if widen else 3,
                color=box_color,
                position="ul",
            )

        # Top banner so cards are obviously loitering even on dark/silhouette frames
        h, w = color_frame.shape[:2]
        banner_h = max(28, h // 14)
        overlay = color_frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, banner_h), box_color, -1)
        cv2.addWeighted(overlay, 0.75, color_frame, 0.25, 0, color_frame)
        title = banner
        if self.severity == SeverityEnum.loitering and level:
            title = f"LOITERING · {str(level).upper()}"
        if self.severity == SeverityEnum.abandoned:
            title = "ABANDONED BAG"
        if self.zones:
            title = f"{title} · {self.zones[0]}"
        if isinstance(self.metadata, dict) and self.metadata.get("sop_id"):
            title = f"{title} · {self.metadata.get('sop_id')}"
        cv2.putText(
            color_frame,
            title,
            (12, int(banner_h * 0.72)),
            cv2.FONT_HERSHEY_SIMPLEX,
            max(0.55, h / 700),
            (0, 0, 0),
            2,
            cv2.LINE_AA,
        )


    def get_data(self, ended: bool) -> dict:
        end_time = None

        if ended:
            if self.severity == SeverityEnum.alert:
                end_time = self.last_alert_time
            elif self.severity == SeverityEnum.intrusion:
                end_time = self.last_intrusion_time
            elif self.severity == SeverityEnum.loitering:
                end_time = self.last_loitering_time
            elif self.severity == SeverityEnum.abandoned:
                end_time = self.last_abandoned_time
            elif self.severity == SeverityEnum.theft:
                end_time = self.last_theft_time
            else:
                end_time = self.last_detection_time

        return copy.deepcopy(
            {
                ReviewSegment.id.name: self.id,
                ReviewSegment.camera.name: self.camera,
                ReviewSegment.start_time.name: self.start_time,
                ReviewSegment.end_time.name: end_time,
                ReviewSegment.severity.name: self.severity.value,
                ReviewSegment.thumb_path.name: self.frame_path,
                ReviewSegment.data.name: {
                    "detections": list(set(self.detections.keys())),
                    "objects": list(set(self.detections.values())),
                    "verified_objects": [
                        o for o in self.detections.values() if "-verified" in o
                    ],
                    "sub_labels": list(self.sub_labels.values()),
                    "zones": self.zones,
                    "audio": list(self.audio),
                    "thumb_time": self.thumb_time,
                    "metadata": self.metadata,
                },
            }
        )


class ActiveObjects:
    """Categorize tracks into independent review lanes.

    Mode contract (zone flags drive behavior; never mix rules):

    1) LOITERING ONLY  — alert only after in-zone dwell >= loitering_time
    2) INTRUSION ONLY  — alert instantly on zone enter / latch
    3) THEFT          — person↔asset association + carry + exit/missing
    4) BOTH ON SAME ZONE/CAMERA — parallel cards (never block each other)
    """

    def __init__(
        self,
        frame_time: float,
        camera_config: CameraConfig,
        all_objects: list[TrackedObject],
        loitering_engine: LoiteringEngine | None = None,
        enforce_loitering_cooldown: bool = True,
        abandoned_engine: AbandonedEngine | None = None,
        theft_engine: TheftEngine | None = None,
        enforce_abandoned_cooldown: bool = True,
        enforce_theft_cooldown: bool = True,
    ):
        self.camera_config = camera_config
        self.loitering_verdicts: dict[str, LoiteringVerdict] = {}
        self.abandoned_verdicts: dict[str, AbandonedVerdict] = {}
        self.theft_verdicts: dict[str, TheftVerdict] = {}

        # get current categorization of objects to know if
        # these objects are currently being categorized
        self.categorized_objects = {
            "alerts": [],
            "detections": [],
            "intrusion": [],
            "loitering": [],
            "abandoned": [],
            "theft": [],
        }

        # Theft needs the full object list (person + assets) before filters.
        if theft_engine is not None:
            obj_dicts = [
                (o if isinstance(o, dict) else o.to_dict()) for o in all_objects
            ]
            self.theft_verdicts = theft_engine.process(
                camera_config,
                obj_dicts,
                frame_time,
                enforce_cooldown=enforce_theft_cooldown,
            )

        for o in all_objects:
            # Loitering is ONLY complete when the tracker confirmed dwell.
            # Never treat "in current_zones" as loitering — dual-mode zones
            # put tracks in current_zones instantly for intrusion.
            confirmed_zones = set(o.get("zone_loitering_confirmed") or [])
            in_completed_loitering = False
            for zone_name in confirmed_zones:
                zone = camera_config.zones.get(zone_name)
                if (
                    zone
                    and zone.loitering.enabled
                    and (
                        len(zone.loitering.objects) == 0
                        or o["label"] in zone.loitering.objects
                    )
                ):
                    in_completed_loitering = True
                    break

            # Intrusion candidates must never be filtered out — enter = instant.
            intrusion_latched = set(o.get("zone_intrusion_latched") or [])
            current_zones = set(o.get("current_zones") or [])
            in_intrusion = False
            for zone_name in current_zones | intrusion_latched:
                zone = camera_config.zones.get(zone_name)
                if not zone or not zone.intrusion.enabled:
                    continue
                if (
                    len(zone.intrusion.objects) == 0
                    or o["label"] in zone.intrusion.objects
                ):
                    in_intrusion = True
                    break

            has_loiter_pending = bool(
                o.get("pending_loitering")
                or o.get("zone_loitering_active")
                or confirmed_zones
            )
            is_theft_person = o["id"] in self.theft_verdicts

            if (
                o["motionless_count"] >= camera_config.detect.stationary.threshold
                and not has_loiter_pending
                and not in_completed_loitering
                and not in_intrusion
                and not is_theft_person
            ):
                # no stationary objects unless behavior-zone activity
                continue

            if (
                o["position_changes"] == 0
                and not in_intrusion
                and not has_loiter_pending
                and not in_completed_loitering
                and not is_theft_person
            ):
                # New tracks that have not "moved" yet still count for
                # intrusion/loitering zone membership.
                continue

            # Stationary objects are only refreshed on an interval, so their
            # frame_time often lags the current frame. Behavior-zone tracks
            # must still be evaluated every cycle.
            is_behavior_candidate = bool(
                has_loiter_pending
                or in_completed_loitering
                or in_intrusion
                or is_theft_person
            )
            if o["frame_time"] != frame_time and not is_behavior_candidate:
                # object must be detected in this frame
                continue

            if o["false_positive"]:
                # object must not be a false positive
                continue

            # Behavior-zone state on this track (pending dwell / confirmed /
            # grace / intrusion). These must never fall through to Object Alerts.
            loiter_active = set(o.get("zone_loitering_active") or [])
            loiter_confirmed = set(o.get("zone_loitering_confirmed") or [])
            has_loiter_state = bool(
                o.get("pending_loitering") or loiter_active or loiter_confirmed
            )
            behavior_entered = False
            for zone_name in o.get("entered_zones") or []:
                zone = camera_config.zones.get(zone_name)
                if not zone:
                    continue
                if getattr(zone.loitering, "enabled", False) or getattr(
                    zone.intrusion, "enabled", False
                ) or getattr(zone.theft, "enabled", False):
                    behavior_entered = True
                    break

            # LOITERING — only after confirmed in-zone dwell (>= loitering_time).
            # Never start from current_zones alone (intrusion shares that list).
            is_loitering = False
            failed_verification = False
            for zone_name in sorted(loiter_confirmed):
                zone = camera_config.zones.get(zone_name)
                if not zone or not zone.loitering.enabled:
                    continue
                if (
                    len(zone.loitering.objects) > 0
                    and o["label"] not in zone.loitering.objects
                ):
                    continue

                # Hard gate: in-zone accumulated seconds must meet loitering_time
                dwell_map = o.get("zone_loitering_dwell") or {}
                try:
                    measured = float(dwell_map.get(zone_name) or 0)
                except (TypeError, ValueError):
                    measured = 0.0
                try:
                    from frigate.behavior.sop_router import get_sop_router

                    sop_params = get_sop_router().get_effective_parameters(
                        "loitering",
                        getattr(camera_config, "name", "") or "",
                        zone_name,
                    )
                except Exception:
                    sop_params = {}
                required = float(
                    sop_params.get("loitering_time", zone.loitering.loitering_time)
                )
                if measured + 0.05 < required:
                    continue

                if loitering_engine is not None:
                    # Grace hold outside zone: keep card, do not re-burn cooldown
                    in_zone_now = zone_name in (o.get("current_zones") or [])
                    verdict = loitering_engine.evaluate(
                        o,
                        camera_config,
                        zone_name,
                        now=frame_time,
                        enforce_cooldown=(
                            enforce_loitering_cooldown and in_zone_now
                        ),
                    )
                    if not verdict.accepted:
                        failed_verification = True
                        continue
                    self.loitering_verdicts[o["id"]] = verdict

                is_loitering = True
                break

            if is_loitering:
                self.categorized_objects["loitering"].append(o)

            # INTRUSION — instant on zone enter / latch (never waits for dwell).
            # Uses latched OR current membership so flicker does not drop the lane.
            is_intrusion = False
            for zone_name in current_zones | intrusion_latched:
                zone = camera_config.zones.get(zone_name)
                if not zone or not zone.intrusion.enabled:
                    continue
                if (
                    len(zone.intrusion.objects) == 0
                    or o["label"] in zone.intrusion.objects
                ):
                    is_intrusion = True
                    break
            if is_intrusion:
                self.categorized_objects["intrusion"].append(o)

            is_theft = False
            if is_theft_person:
                self.categorized_objects["theft"].append(o)
                is_theft = True

            # Pending dwell / failed verify / behavior-zone track / active
            # intrusion|loitering|theft: never leak into Object Alerts.
            if (
                is_loitering
                or is_intrusion
                or is_theft
                or has_loiter_state
                or in_completed_loitering
                or failed_verification
                or behavior_entered
                or in_intrusion
                or is_theft_person
            ):
                continue

            # Bag labels owned by abandoned (AOD) zones stay off alert/detection tabs.
            if self._is_abandoned_bag_label(o["label"]):
                continue

            if (
                o["label"] in camera_config.review.alerts.labels
                and (
                    not camera_config.review.alerts.required_zones
                    or (
                        len(o["current_zones"]) > 0
                        and set(o["current_zones"])
                        & set(camera_config.review.alerts.required_zones)
                    )
                )
                and camera_config.review.alerts.enabled
            ):
                self.categorized_objects["alerts"].append(o)
                continue

            if (
                (
                    camera_config.review.detections.labels is None
                    or o["label"] in camera_config.review.detections.labels
                )
                and (
                    not camera_config.review.detections.required_zones
                    or (
                        len(o["current_zones"]) > 0
                        and set(o["current_zones"])
                        & set(camera_config.review.detections.required_zones)
                    )
                )
                and camera_config.review.detections.enabled
            ):
                self.categorized_objects["detections"].append(o)
                continue

        # Second pass: abandoned baggage needs bag+person association.
        if abandoned_engine is not None:
            self._evaluate_abandoned(
                all_objects,
                frame_time,
                abandoned_engine,
                enforce_abandoned_cooldown,
            )

    def _is_abandoned_bag_label(self, label: str) -> bool:
        for zone in self.camera_config.zones.values():
            abandoned = getattr(zone, "abandoned", None)
            if not abandoned or not abandoned.enabled:
                continue
            bag_objects = list(abandoned.bag_objects or [])
            if not bag_objects or label in bag_objects:
                return True
        return False

    @staticmethod
    def _as_dict(obj: Any) -> dict[str, Any]:
        if isinstance(obj, dict):
            return obj
        if hasattr(obj, "to_dict"):
            try:
                return obj.to_dict()
            except Exception:
                pass
        data = getattr(obj, "obj_data", None)
        if isinstance(data, dict):
            return data
        return {}

    @staticmethod
    def _point_in_zone(zone: Any, point: tuple[float, float]) -> bool:
        contour = getattr(zone, "contour", None)
        if contour is None or len(contour) < 3:
            return False
        try:
            return cv2.pointPolygonTest(contour, point, False) >= 0
        except Exception:
            return False

    def _bag_in_abandoned_zone(
        self, bag: dict[str, Any], zone_name: str, zone: Any
    ) -> bool:
        if zone_name in (bag.get("current_zones") or []):
            return True
        box = bag.get("box") or []
        centroid = bag.get("centroid")
        if centroid and len(centroid) >= 2:
            pt = (float(centroid[0]), float(centroid[1]))
        elif len(box) >= 4:
            pt = ((float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2)
        else:
            return False
        return self._point_in_zone(zone, pt)

    def _evaluate_abandoned(
        self,
        all_objects: list[TrackedObject],
        frame_time: float,
        abandoned_engine: AbandonedEngine,
        enforce_cooldown: bool,
    ) -> None:
        object_dicts = [self._as_dict(o) for o in all_objects]
        object_dicts = [d for d in object_dicts if d and not d.get("false_positive")]
        person_tracks = [
            d
            for d in object_dicts
            if d.get("label") == "person" or d.get("label") in ("person",)
        ]
        # Keep person tracks that match any zone's person_objects (default person).
        bag_by_id: dict[str, Any] = {}
        for zone_name, zone in self.camera_config.zones.items():
            abandoned = getattr(zone, "abandoned", None)
            if not abandoned or not abandoned.enabled:
                continue
            bag_labels = set(abandoned.bag_objects or ["suitcase", "handbag", "backpack"])
            person_labels = set(abandoned.person_objects or ["person"])
            persons = [p for p in object_dicts if p.get("label") in person_labels]
            if not persons:
                persons = person_tracks
            for obj in object_dicts:
                if obj.get("label") not in bag_labels:
                    continue
                if not self._bag_in_abandoned_zone(obj, zone_name, zone):
                    continue
                verdict = abandoned_engine.evaluate(
                    obj,
                    persons,
                    self.camera_config,
                    zone_name,
                    now=frame_time,
                    enforce_cooldown=enforce_cooldown,
                )
                if not verdict.accepted:
                    continue
                bag_id = str(obj.get("id") or "")
                self.abandoned_verdicts[bag_id] = verdict
                if bag_id not in bag_by_id:
                    # Keep dict form (same as loitering/intrusion lanes).
                    bag_by_id[bag_id] = obj
                    zones = list(obj.get("current_zones") or [])
                    if zone_name not in zones:
                        zones.append(zone_name)
                    obj["current_zones"] = zones
                    obj["zone_abandoned_confirmed"] = [zone_name]
                    self.categorized_objects["abandoned"].append(obj)

    def has_active_objects(self) -> bool:
        return (
            len(self.categorized_objects["alerts"]) > 0
            or len(self.categorized_objects["detections"]) > 0
            or len(self.categorized_objects["intrusion"]) > 0
            or len(self.categorized_objects["loitering"]) > 0
            or len(self.categorized_objects["abandoned"]) > 0
            or len(self.categorized_objects["theft"]) > 0
            or any(v.accepted for v in self.theft_verdicts.values())
        )

    def has_activity_category(self, severity: SeverityEnum) -> bool:
        if (
            severity == SeverityEnum.alert
            and len(self.categorized_objects["alerts"]) > 0
        ):
            return True

        if (
            severity == SeverityEnum.detection
            and len(self.categorized_objects["detections"]) > 0
        ):
            return True

        if (
            severity == SeverityEnum.intrusion
            and len(self.categorized_objects["intrusion"]) > 0
        ):
            return True

        if (
            severity == SeverityEnum.loitering
            and len(self.categorized_objects["loitering"]) > 0
        ):
            return True

        if (
            severity == SeverityEnum.abandoned
            and len(self.categorized_objects["abandoned"]) > 0
        ):
            return True

        if severity == SeverityEnum.theft:
            return (
                len(self.categorized_objects["theft"]) > 0
                or any(v.accepted for v in self.theft_verdicts.values())
            )

        return False

    def get_all_objects(self) -> list[TrackedObject]:
        return (
            self.categorized_objects["alerts"]
            + self.categorized_objects["intrusion"]
            + self.categorized_objects["loitering"]
            + self.categorized_objects["abandoned"]
            + self.categorized_objects["theft"]
            + self.categorized_objects["detections"]
        )

    def primary_loitering_metadata(self) -> dict[str, Any] | None:
        """Return metadata from the highest-risk accepted loitering verdict."""
        if not self.loitering_verdicts:
            return None
        best_id, best = max(
            self.loitering_verdicts.items(), key=lambda item: item[1].risk_score
        )
        return self.metadata_for_loitering_id(best_id)

    def metadata_for_loitering_id(self, object_id: str) -> dict[str, Any] | None:
        """Metadata locked to a single track — never swaps person mid-incident."""
        verdict = self.loitering_verdicts.get(object_id)
        if verdict is None:
            return None
        meta = verdict.to_metadata()
        meta["loitering_object_ids"] = [object_id]
        meta["primary_object_id"] = object_id
        obj = self.loitering_object_by_id(object_id)
        if obj is not None and verdict.dwell_seconds > 0:
            try:
                now_ts = float(obj.get("frame_time") or 0)
            except (TypeError, ValueError):
                now_ts = 0.0
            if now_ts > 0:
                # Enter stamp = loitering-accepted time minus measured in-zone dwell.
                meta["enter_time"] = round(now_ts - float(verdict.dwell_seconds), 3)
                meta["loitering_time"] = round(now_ts, 3)
        return meta

    def loitering_object_by_id(self, object_id: str) -> dict[str, Any] | None:
        for obj in self.categorized_objects["loitering"]:
            if obj["id"] == object_id:
                return obj
        return None

    def intrusion_object_by_id(self, object_id: str) -> dict[str, Any] | None:
        for obj in self.categorized_objects["intrusion"]:
            if obj["id"] == object_id:
                return obj
        return None

    def metadata_for_intrusion_id(self, object_id: str) -> dict[str, Any] | None:
        """Metadata locked to a single intrusion track — never swaps mid-incident."""
        obj = self.intrusion_object_by_id(object_id)
        if obj is None:
            return None
        # Prefer sticky latch over flickering current_zones, and prefer
        # intrusion-only zones when multiple are present.
        latched_zones = [
            z
            for z in (obj.get("zone_intrusion_latched") or [])
            if z in self.camera_config.zones
            and getattr(self.camera_config.zones[z].intrusion, "enabled", False)
        ]
        current_intrusion = [
            z
            for z in (obj.get("current_zones") or [])
            if z in self.camera_config.zones
            and getattr(self.camera_config.zones[z].intrusion, "enabled", False)
        ]
        candidates = latched_zones or current_intrusion
        dedicated = [
            z
            for z in candidates
            if not getattr(self.camera_config.zones[z].loitering, "enabled", False)
        ]
        intrusion_zones = dedicated or candidates
        sub = obj.get("sub_label")
        identity = sub[0] if isinstance(sub, (list, tuple)) and sub else sub
        return {
            "primary_object_id": object_id,
            "intrusion_object_ids": [object_id],
            "zone": intrusion_zones[0] if intrusion_zones else None,
            "identity": identity,
        }

    def primary_intrusion_metadata(self) -> dict[str, Any] | None:
        """Pick a single intrusion subject (oldest track) for a new card."""
        objs = self.categorized_objects["intrusion"]
        if not objs:
            return None
        best = min(objs, key=lambda o: float(o.get("start_time") or 0))
        return self.metadata_for_intrusion_id(best["id"])

    def abandoned_object_by_id(self, object_id: str) -> dict[str, Any] | None:
        for obj in self.categorized_objects["abandoned"]:
            if obj["id"] == object_id:
                return obj
        return None

    def theft_object_by_id(self, object_id: str) -> dict[str, Any] | None:
        for obj in self.categorized_objects["theft"]:
            if obj["id"] == object_id:
                return obj
        return None

    def metadata_for_abandoned_id(self, object_id: str) -> dict[str, Any] | None:
        verdict = self.abandoned_verdicts.get(object_id)
        if verdict is None:
            return None
        return verdict.to_metadata()

    def primary_abandoned_metadata(self) -> dict[str, Any] | None:
        if not self.abandoned_verdicts:
            return None
        best_id, _best = max(
            self.abandoned_verdicts.items(),
            key=lambda item: item[1].alone_seconds,
        )
        return self.metadata_for_abandoned_id(best_id)

    def metadata_for_theft_id(self, object_id: str) -> dict[str, Any] | None:
        verdict = self.theft_verdicts.get(object_id)
        if verdict is None:
            return None
        meta = verdict.to_metadata()
        meta["theft_object_ids"] = [object_id]
        meta["primary_object_id"] = object_id
        return meta

    def primary_theft_metadata(self) -> dict[str, Any] | None:
        if not self.theft_verdicts:
            return None
        best_id, _best = max(
            self.theft_verdicts.items(), key=lambda item: item[1].risk_score
        )
        return self.metadata_for_theft_id(best_id)


class ReviewSegmentMaintainer(threading.Thread):
    """Maintain review segments.

    Each camera may have parallel lanes so intrusion, loitering, abandoned, and theft
    work at the same time on the same camera without stealing each other:

      - ``intrusion``  → instant zone-enter cards
      - ``loitering``  → verified dwell cards
      - ``abandoned``  → unattended bag cards (AOD)
      - ``theft``      → verified asset-removal cards
      - ``default``    → generic object alert / detection cards
    """

    LANE_INTRUSION = "intrusion"
    LANE_LOITERING = "loitering"
    LANE_ABANDONED = "abandoned"
    LANE_THEFT = "theft"
    LANE_DEFAULT = "default"

    def __init__(self, config: FrigateConfig, stop_event: MpEvent):
        super().__init__(name="review_segment_maintainer")
        self.config = config
        # camera -> {lane -> PendingReviewSegment}
        self.active_review_segments: dict[str, dict[str, PendingReviewSegment]] = {}
        self.frame_manager = SharedMemoryFrameManager()

        # create communication for review segments
        self.requestor = InterProcessRequestor()
        self.config_subscriber = CameraConfigUpdateSubscriber(
            config,
            config.cameras,
            [
                CameraConfigUpdateEnum.add,
                CameraConfigUpdateEnum.enabled,
                CameraConfigUpdateEnum.record,
                CameraConfigUpdateEnum.remove,
                CameraConfigUpdateEnum.review,
                CameraConfigUpdateEnum.zones,
            ],
        )
        self.detection_subscriber = DetectionSubscriber(DetectionTypeEnum.all.value)
        self.review_publisher = ReviewDataPublisher("")
        self.loitering_engine = LoiteringEngine()
        self.abandoned_engine = AbandonedEngine()
        self.theft_engine = TheftEngine()
        self._occupancy_last: dict[str, float] = {}

        # manual events
        self.indefinite_events: dict[str, dict[str, Any]] = {}

        # ensure dirs
        Path(os.path.join(CLIPS_DIR, "review")).mkdir(exist_ok=True)

        self.stop_event = stop_event

        # clear ongoing review segments from last instance
        self.requestor.send_data(CLEAR_ONGOING_REVIEW_SEGMENTS, "")

    @staticmethod
    def _lane_for_severity(severity: SeverityEnum) -> str:
        if severity == SeverityEnum.intrusion:
            return ReviewSegmentMaintainer.LANE_INTRUSION
        if severity == SeverityEnum.loitering:
            return ReviewSegmentMaintainer.LANE_LOITERING
        if severity == SeverityEnum.abandoned:
            return ReviewSegmentMaintainer.LANE_ABANDONED
        if severity == SeverityEnum.theft:
            return ReviewSegmentMaintainer.LANE_THEFT
        return ReviewSegmentMaintainer.LANE_DEFAULT

    @staticmethod
    def _sop_labels(
        metadata: dict[str, Any] | None,
        detections: dict[str, str] | None = None,
    ) -> list[str]:
        labels: list[str] = []
        if metadata:
            for key in ("asset_label", "object", "bag_label"):
                value = metadata.get(key)
                if value and str(value) not in labels:
                    labels.append(str(value))
        if detections:
            for value in detections.values():
                if value and str(value) not in labels:
                    labels.append(str(value))
        return labels

    def _apply_sop_policy(
        self,
        severity: SeverityEnum,
        camera: str,
        zone: str,
        metadata: dict[str, Any] | None,
        detections: dict[str, str] | None = None,
    ) -> tuple[bool, dict[str, Any] | None, SOPDecision | None]:
        """Gate and enrich behavior-lane cards using config/sops/<module> YAML."""
        if severity not in (
            SeverityEnum.intrusion,
            SeverityEnum.loitering,
            SeverityEnum.abandoned,
            SeverityEnum.theft,
        ):
            return True, metadata, None

        labels = self._sop_labels(metadata, detections)
        identity = None
        if metadata:
            identity = metadata.get("identity")
        decision = get_sop_router().evaluate(
            module_engine=severity.value,
            camera=camera,
            zone=zone or ((metadata or {}).get("zone") or ""),
            labels=labels,
            identity=str(identity) if identity else None,
        )
        if not decision.should_publish:
            logger.info(
                "SOP suppressed %s card on %s/%s (%s)",
                severity.value,
                camera,
                zone or (metadata or {}).get("zone"),
                decision.reason,
            )
            return False, metadata, decision

        if severity == SeverityEnum.intrusion:
            access = get_sop_router().evaluate(
                "access_control",
                camera,
                zone or ((metadata or {}).get("zone") or ""),
                labels=labels or ["person"],
                identity=str(identity) if identity else "unknown",
            )
            if access.reason == "matched" and access.matches:
                decision.matches.extend(access.matches)

        enriched = decision.apply_to_metadata(metadata)
        return True, enriched, decision

    def _refresh_sop_metadata(
        self,
        segment: PendingReviewSegment,
        metadata: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Re-attach SOP fields when engine metadata is refreshed on an open card."""
        zone_name = ""
        if metadata:
            zone_name = str(metadata.get("zone") or "")
        if not zone_name and segment.zones:
            zone_name = segment.zones[0]
        allowed, enriched, _decision = self._apply_sop_policy(
            segment.severity,
            segment.camera,
            zone_name,
            metadata,
            detections=segment.detections,
        )
        if allowed:
            return enriched
        merged = dict(metadata or {})
        previous = segment.metadata or {}
        for key in (
            "sop_id",
            "sop_title",
            "sop_category",
            "sop_severity",
            "ui_badge_color",
            "widen_bbox",
            "sops",
        ):
            if key in previous and key not in merged:
                merged[key] = previous[key]
        return merged or metadata

    def _camera_lanes(self, camera: str) -> dict[str, PendingReviewSegment]:
        if camera not in self.active_review_segments:
            self.active_review_segments[camera] = {}
        return self.active_review_segments[camera]

    def _get_lane(
        self, camera: str, lane: str
    ) -> Optional[PendingReviewSegment]:
        return self._camera_lanes(camera).get(lane)

    def _set_lane(
        self, camera: str, lane: str, segment: PendingReviewSegment
    ) -> None:
        self._camera_lanes(camera)[lane] = segment

    def _clear_lane(self, camera: str, lane: str) -> None:
        self._camera_lanes(camera).pop(lane, None)

    def _active_segments(self, camera: str) -> list[PendingReviewSegment]:
        return list(self._camera_lanes(camera).values())

    def _publish_review_status(self, camera: str) -> None:
        """MQTT status reflects the highest-priority open lane on this camera."""
        priority = {
            SeverityEnum.abandoned: 5,
            SeverityEnum.intrusion: 4,
            SeverityEnum.theft: 4,
            SeverityEnum.loitering: 3,
            SeverityEnum.alert: 2,
            SeverityEnum.detection: 1,
        }
        active = self._active_segments(camera)
        if not active:
            self.requestor.send_data(f"{camera}/review_status", "NONE")
            return
        best = max(active, key=lambda s: priority.get(s.severity, 0))
        self.requestor.send_data(
            f"{camera}/review_status", best.severity.value.upper()
        )

    def _publish_segment_start(
        self,
        segment: PendingReviewSegment,
    ) -> None:
        """New segment."""
        new_data = segment.get_data(ended=False)
        self.requestor.send_data(UPSERT_REVIEW_SEGMENT, new_data)
        start_data = {k: v for k, v in new_data.items()}
        review_update = {
            "type": "new",
            "before": start_data,
            "after": start_data,
        }
        self.requestor.send_data(
            "reviews",
            json.dumps(review_update),
        )
        self.review_publisher.publish(review_update, segment.camera)
        self._publish_review_status(segment.camera)

    def _publish_segment_update(
        self,
        segment: PendingReviewSegment,
        camera_config: CameraConfig,
        frame,
        objects: list[TrackedObject],
        prev_data: dict[str, Any],
    ) -> None:
        """Update segment."""
        if frame is not None:
            segment.update_frame(camera_config, frame, objects)

        new_data = segment.get_data(ended=False)
        self.requestor.send_data(UPSERT_REVIEW_SEGMENT, new_data)
        review_update = {
            "type": "update",
            "before": {k: v for k, v in prev_data.items()},
            "after": {k: v for k, v in new_data.items()},
        }
        self.requestor.send_data(
            "reviews",
            json.dumps(review_update),
        )
        self.review_publisher.publish(review_update, segment.camera)
        self._publish_review_status(segment.camera)

    def _publish_segment_end(
        self,
        segment: PendingReviewSegment,
        prev_data: dict[str, Any],
    ) -> float:
        """End segment."""
        final_data = segment.get_data(ended=True)
        end_time = final_data[ReviewSegment.end_time.name]
        self.requestor.send_data(UPSERT_REVIEW_SEGMENT, final_data)
        review_update = {
            "type": "end",
            "before": {k: v for k, v in prev_data.items()},
            "after": {k: v for k, v in final_data.items()},
        }
        self.requestor.send_data(
            "reviews",
            json.dumps(review_update),
        )
        self.review_publisher.publish(review_update, segment.camera)
        self._clear_lane(segment.camera, self._lane_for_severity(segment.severity))
        self._publish_review_status(segment.camera)
        return end_time

    def forcibly_end_segment(self, camera: str) -> float:
        """Forcibly end every pending lane for a camera."""
        end_time = 0.0
        for segment in list(self._active_segments(camera)):
            prev_data = segment.get_data(False)
            end_time = self._publish_segment_end(segment, prev_data)
        return end_time

    def update_existing_segment(
        self,
        segment: PendingReviewSegment,
        frame_name: str,
        frame_time: float,
        objects: list[TrackedObject],
    ) -> None:
        """Validate if existing review segment should continue."""
        camera_config = self.config.cameras[segment.camera]

        # get active objects + objects loitering in loitering zones
        # While an open loitering review is active, do not re-apply cooldown
        # or the segment will lose activity and end immediately.
        enforce_cooldown = segment.severity not in (
            SeverityEnum.loitering,
            SeverityEnum.abandoned,
        )
        enforce_theft_cooldown = segment.severity != SeverityEnum.theft
        activity = ActiveObjects(
            frame_time,
            camera_config,
            objects,
            self.loitering_engine,
            enforce_loitering_cooldown=enforce_cooldown,
            abandoned_engine=self.abandoned_engine,
            theft_engine=self.theft_engine,
            enforce_abandoned_cooldown=segment.severity != SeverityEnum.abandoned,
            enforce_theft_cooldown=enforce_theft_cooldown,
        )
        prev_data = segment.get_data(False)
        has_activity = False

        # Person A fully exhausted grace / track gone → close card.
        # Brief leave within grace keeps the SAME person ID alive.
        # Person B never inherits this card.
        if segment.severity == SeverityEnum.loitering:
            sticky_id = (segment.metadata or {}).get("primary_object_id")
            if sticky_id and not self._primary_loitering_alive(
                sticky_id, objects, camera_config
            ):
                self._lock_loitering_to_primary(segment, activity)
                self._publish_segment_end(segment, prev_data)
                return

        # Intrusion must NOT end on a single missed frame — that produced
        # 0.2s cards with no playable video/details. Lifetime is cut off
        # below after last_intrusion_time + grace (same pattern as detection).
        # Loitering early-close above is intentionally unchanged.

        if segment.severity == SeverityEnum.abandoned:
            sticky_id = (segment.metadata or {}).get("primary_object_id")
            if sticky_id and not self._primary_abandoned_alive(sticky_id, objects):
                self._publish_segment_end(segment, prev_data)
                return

        # Lane-scoped activity: each card only cares about its own concept.
        # Intrusion and loitering never upgrade/steal each other.
        if segment.severity == SeverityEnum.loitering:
            lane_active = activity.has_activity_category(SeverityEnum.loitering)
        elif segment.severity == SeverityEnum.intrusion:
            lane_active = activity.has_activity_category(SeverityEnum.intrusion)
        elif segment.severity == SeverityEnum.abandoned:
            lane_active = activity.has_activity_category(SeverityEnum.abandoned)
        elif segment.severity == SeverityEnum.theft:
            lane_active = activity.has_activity_category(SeverityEnum.theft)
        else:
            lane_active = activity.has_activity_category(
                SeverityEnum.alert
            ) or activity.has_activity_category(SeverityEnum.detection)

        if lane_active:
            has_activity = True
            should_update_image = False
            should_update_state = False

            if segment.severity == SeverityEnum.loitering:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_alive = self._primary_loitering_alive(
                    sticky_id, objects, camera_config
                )
                primary_active = bool(
                    sticky_id and activity.loitering_object_by_id(sticky_id)
                )
                if not sticky_id:
                    segment.metadata = self._refresh_sop_metadata(
                        segment, activity.primary_loitering_metadata()
                    )
                    sticky_id = (segment.metadata or {}).get("primary_object_id")
                    self._lock_loitering_to_primary(segment, activity)
                    segment.last_loitering_time = frame_time
                    self._mark_loitering_cooldowns(
                        activity, camera_config, frame_time, only_id=sticky_id
                    )
                    should_update_state = True
                    should_update_image = True
                elif primary_alive:
                    if primary_active:
                        meta = activity.metadata_for_loitering_id(sticky_id)
                        if meta:
                            segment.metadata = self._refresh_sop_metadata(
                                segment, meta
                            )
                    segment.last_loitering_time = frame_time
                    self._lock_loitering_to_primary(segment, activity)
                    should_update_state = True
                else:
                    self._lock_loitering_to_primary(segment, activity)

            elif segment.severity == SeverityEnum.intrusion:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_alive = self._primary_intrusion_alive(
                    sticky_id, objects, camera_config
                )
                primary_active = bool(
                    sticky_id and activity.intrusion_object_by_id(sticky_id)
                )
                if not sticky_id:
                    segment.metadata = self._refresh_sop_metadata(
                        segment, activity.primary_intrusion_metadata()
                    )
                    sticky_id = (segment.metadata or {}).get("primary_object_id")
                    self._lock_intrusion_to_primary(segment, activity)
                    segment.last_intrusion_time = frame_time
                    should_update_state = True
                    should_update_image = True
                elif primary_alive:
                    if primary_active:
                        meta = activity.metadata_for_intrusion_id(sticky_id)
                        if meta:
                            segment.metadata = self._refresh_sop_metadata(
                                segment, meta
                            )
                    segment.last_intrusion_time = frame_time
                    self._lock_intrusion_to_primary(segment, activity)
                    should_update_state = True
                else:
                    self._lock_intrusion_to_primary(segment, activity)

            elif segment.severity == SeverityEnum.abandoned:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_active = bool(
                    sticky_id and activity.abandoned_object_by_id(sticky_id)
                )
                if not sticky_id:
                    segment.metadata = self._refresh_sop_metadata(
                        segment, activity.primary_abandoned_metadata()
                    )
                    sticky_id = (segment.metadata or {}).get("primary_object_id")
                    segment.last_abandoned_time = frame_time
                    self._mark_abandoned_cooldowns(
                        activity, camera_config, frame_time, only_id=sticky_id
                    )
                    should_update_state = True
                    should_update_image = True
                elif primary_active:
                    meta = activity.metadata_for_abandoned_id(sticky_id)
                    if meta:
                        segment.metadata = self._refresh_sop_metadata(
                            segment, meta
                        )
                    segment.last_abandoned_time = frame_time
                    should_update_state = True
                else:
                    segment.last_abandoned_time = frame_time

            elif segment.severity == SeverityEnum.theft:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_active = bool(
                    sticky_id and activity.theft_object_by_id(sticky_id)
                )
                if not sticky_id:
                    segment.metadata = self._refresh_sop_metadata(
                        segment, activity.primary_theft_metadata()
                    )
                    sticky_id = (segment.metadata or {}).get("primary_object_id")
                    self._lock_theft_to_primary(segment, activity)
                    segment.last_theft_time = frame_time
                    self._mark_theft_cooldowns(
                        activity, camera_config, frame_time, only_id=sticky_id
                    )
                    should_update_state = True
                    should_update_image = True
                elif primary_active:
                    meta = activity.metadata_for_theft_id(sticky_id)
                    if meta:
                        segment.metadata = self._refresh_sop_metadata(
                            segment, meta
                        )
                    segment.last_theft_time = frame_time
                    self._lock_theft_to_primary(segment, activity)
                    should_update_state = True
                else:
                    # Keep card alive briefly while person still tracked
                    if sticky_id and any(
                        (o["id"] if isinstance(o, dict) else getattr(o, "id", None))
                        == sticky_id
                        for o in objects
                    ):
                        segment.last_theft_time = frame_time
                    self._lock_theft_to_primary(segment, activity)

            else:
                if activity.has_activity_category(SeverityEnum.alert):
                    segment.last_alert_time = frame_time
                    if segment.severity == SeverityEnum.detection:
                        segment.severity = SeverityEnum.alert
                        should_update_state = True
                        should_update_image = True
                if activity.has_activity_category(SeverityEnum.detection):
                    segment.last_detection_time = frame_time

            sticky_id = (segment.metadata or {}).get("primary_object_id")
            for object in activity.get_all_objects():
                if segment.severity == SeverityEnum.loitering:
                    if sticky_id and object["id"] != sticky_id:
                        continue
                    if object not in activity.categorized_objects["loitering"]:
                        continue
                elif segment.severity == SeverityEnum.intrusion:
                    if sticky_id and object["id"] != sticky_id:
                        continue
                    if object not in activity.categorized_objects["intrusion"]:
                        continue
                elif segment.severity == SeverityEnum.abandoned:
                    if sticky_id and object["id"] != sticky_id:
                        continue
                    if object not in activity.categorized_objects["abandoned"]:
                        continue
                elif segment.severity == SeverityEnum.theft:
                    if sticky_id and object["id"] != sticky_id:
                        continue
                    if object not in activity.categorized_objects["theft"]:
                        continue
                else:
                    # Default lane: generic alerts/detections only
                    if (
                        object not in activity.categorized_objects["alerts"]
                        and object not in activity.categorized_objects["detections"]
                    ):
                        continue
                    is_alert_object = object in activity.categorized_objects["alerts"]
                    if not is_alert_object and segment.severity == SeverityEnum.alert:
                        if object["start_time"] > segment.last_alert_time:
                            continue

                if not object["sub_label"]:
                    segment.detections[object["id"]] = object["label"]
                elif object["sub_label"][0] in self.config.model.all_attributes:
                    segment.detections[object["id"]] = object["sub_label"][0]
                else:
                    segment.detections[object["id"]] = f"{object['label']}-verified"
                    segment.sub_labels[object["id"]] = object["sub_label"][0]

                if len(object["current_zones"]) > 0:
                    for zone in object["current_zones"]:
                        if zone not in segment.zones:
                            segment.zones.append(zone)

            if segment.severity == SeverityEnum.loitering:
                self._lock_loitering_to_primary(segment, activity)
            elif segment.severity == SeverityEnum.intrusion:
                self._lock_intrusion_to_primary(segment, activity)
            elif segment.severity == SeverityEnum.abandoned:
                sticky = (segment.metadata or {}).get("primary_object_id")
                if sticky and sticky in segment.detections:
                    segment.detections = {sticky: segment.detections[sticky]}
            elif segment.severity == SeverityEnum.theft:
                self._lock_theft_to_primary(segment, activity)

            if len(activity.get_all_objects()) > segment.frame_active_count:
                should_update_state = True
                should_update_image = True

            if prev_data["data"]["sub_labels"] != list(segment.sub_labels.values()):
                should_update_state = True

            if should_update_state:
                try:
                    if should_update_image:
                        yuv_frame = self.frame_manager.get(
                            frame_name, camera_config.frame_shape_yuv
                        )

                        if yuv_frame is None:
                            logger.debug(f"Failed to get frame {frame_name} from SHM")
                            return
                    else:
                        yuv_frame = None

                    self._publish_segment_update(
                        segment,
                        camera_config,
                        yuv_frame,
                        self._frame_objects_for_segment(segment, activity),
                        prev_data,
                    )
                    self.frame_manager.close(frame_name)
                except FileNotFoundError:
                    return

        if not has_activity:
            # Same person ID still in grace leave window — keep card alive.
            if segment.severity == SeverityEnum.loitering:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                if sticky_id and self._primary_loitering_alive(
                    sticky_id, objects, camera_config
                ):
                    segment.last_loitering_time = frame_time
                    self._lock_loitering_to_primary(segment, activity)
            elif segment.severity == SeverityEnum.intrusion:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                if sticky_id and self._primary_intrusion_alive(
                    sticky_id, objects, camera_config
                ):
                    segment.last_intrusion_time = frame_time
                    self._lock_intrusion_to_primary(segment, activity)

            if not segment.has_frame:
                try:
                    yuv_frame = self.frame_manager.get(
                        frame_name, camera_config.frame_shape_yuv
                    )

                    if yuv_frame is None:
                        logger.debug(f"Failed to get frame {frame_name} from SHM")
                        return

                    segment.save_full_frame(
                        camera_config,
                        yuv_frame,
                        self._frame_objects_for_segment(segment, activity),
                    )
                    self.frame_manager.close(frame_name)
                    self._publish_segment_update(
                        segment, camera_config, None, [], prev_data
                    )
                except FileNotFoundError:
                    return

            if segment.severity == SeverityEnum.alert and frame_time > (
                segment.last_alert_time + camera_config.review.alerts.cutoff_time
            ):
                # Behavior-zone activity belongs on intrusion/loitering lanes —
                # end the Object Alert so those concepts own the event.
                if self._segment_has_loitering_candidate(segment, objects):
                    self._publish_segment_end(segment, prev_data)
                    return

                needs_new_detection = (
                    segment.last_detection_time > segment.last_alert_time
                    and (
                        segment.last_detection_time
                        + camera_config.review.detections.cutoff_time
                    )
                    > frame_time
                )
                last_detection_time = segment.last_detection_time

                end_time = self._publish_segment_end(segment, prev_data)

                if needs_new_detection and not self._get_lane(
                    activity.camera_config.name, self.LANE_DEFAULT
                ):
                    new_detections: dict[str, str] = {}
                    new_zones = set()

                    for o in activity.categorized_objects["detections"]:
                        new_detections[o["id"]] = o["label"]
                        new_zones.update(o["current_zones"])

                    if new_detections:
                        det_seg = PendingReviewSegment(
                            activity.camera_config.name,
                            end_time,
                            SeverityEnum.detection,
                            new_detections,
                            sub_labels={},
                            audio=set(),
                            zones=list(new_zones),
                        )
                        det_seg.last_detection_time = last_detection_time
                        self._set_lane(
                            activity.camera_config.name, self.LANE_DEFAULT, det_seg
                        )
                        self._publish_segment_start(det_seg)
            elif segment.severity == SeverityEnum.intrusion:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_alive = self._primary_intrusion_alive(
                    sticky_id, objects, camera_config
                )
                if primary_alive:
                    segment.last_intrusion_time = frame_time
                cutoff = min(10, camera_config.review.detections.cutoff_time)
                if not primary_alive and frame_time > (
                    (segment.last_intrusion_time or segment.start_time) + cutoff
                ):
                    self._publish_segment_end(segment, prev_data)
            elif segment.severity == SeverityEnum.loitering:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_alive = self._primary_loitering_alive(
                    sticky_id, objects, camera_config
                )
                # Keep card during grace for the SAME person ID only.
                # Never hand off to person B.
                if primary_alive:
                    segment.last_loitering_time = frame_time
                cutoff = min(15, camera_config.review.detections.cutoff_time)
                if not primary_alive and frame_time > (
                    (segment.last_loitering_time or segment.start_time) + cutoff
                ):
                    self._publish_segment_end(segment, prev_data)
            elif segment.severity == SeverityEnum.theft:
                sticky_id = (segment.metadata or {}).get("primary_object_id")
                primary_active = bool(
                    sticky_id and activity.theft_object_by_id(sticky_id)
                )
                primary_alive = bool(
                    sticky_id
                    and any(
                        (o["id"] if isinstance(o, dict) else getattr(o, "id", None))
                        == sticky_id
                        for o in objects
                    )
                )
                if primary_active or primary_alive:
                    segment.last_theft_time = frame_time
                cutoff = min(15, camera_config.review.detections.cutoff_time)
                if not primary_alive and frame_time > (
                    (segment.last_theft_time or segment.start_time) + cutoff
                ):
                    self._publish_segment_end(segment, prev_data)
            elif segment.severity == SeverityEnum.detection and frame_time > (
                segment.last_detection_time
                + camera_config.review.detections.cutoff_time
            ):
                self._publish_segment_end(segment, prev_data)

    def check_if_new_segment(
        self,
        camera: str,
        frame_name: str,
        frame_time: float,
        objects: list[TrackedObject],
    ) -> None:
        """Open any missing parallel lanes for this camera.

        Intrusion and loitering are independent — both may start on the same
        frame when a person is in both zone types.
        """
        camera_config = self.config.cameras[camera]
        activity = ActiveObjects(
            frame_time,
            camera_config,
            objects,
            self.loitering_engine,
            abandoned_engine=self.abandoned_engine,
            theft_engine=self.theft_engine,
        )

        if activity.has_activity_category(SeverityEnum.intrusion) and not self._get_lane(
            camera, self.LANE_INTRUSION
        ):
            self._start_lane_segment(
                camera,
                frame_name,
                frame_time,
                activity,
                SeverityEnum.intrusion,
            )

        if activity.has_activity_category(SeverityEnum.loitering) and not self._get_lane(
            camera, self.LANE_LOITERING
        ):
            self._start_lane_segment(
                camera,
                frame_name,
                frame_time,
                activity,
                SeverityEnum.loitering,
            )

        if activity.has_activity_category(SeverityEnum.abandoned) and not self._get_lane(
            camera, self.LANE_ABANDONED
        ):
            self._start_lane_segment(
                camera,
                frame_name,
                frame_time,
                activity,
                SeverityEnum.abandoned,
            )

        if activity.has_activity_category(SeverityEnum.theft) and not self._get_lane(
            camera, self.LANE_THEFT
        ):
            self._start_lane_segment(
                camera,
                frame_name,
                frame_time,
                activity,
                SeverityEnum.theft,
            )

        # Generic Object Alert / detection lane — only when alerts/detections
        # are enabled and no behavior-only activity is the sole trigger.
        if not self._get_lane(camera, self.LANE_DEFAULT):
            default_severity: SeverityEnum | None = None
            if (
                camera_config.review.alerts.enabled
                and activity.has_activity_category(SeverityEnum.alert)
            ):
                default_severity = SeverityEnum.alert
            elif (
                camera_config.review.detections.enabled
                and activity.has_activity_category(SeverityEnum.detection)
            ):
                default_severity = SeverityEnum.detection

            if default_severity is not None:
                self._start_lane_segment(
                    camera,
                    frame_name,
                    frame_time,
                    activity,
                    default_severity,
                )

        self._maybe_start_occupancy_segment(
            camera, frame_name, frame_time, objects, activity
        )

    def _start_lane_segment(
        self,
        camera: str,
        frame_name: str,
        frame_time: float,
        activity: ActiveObjects,
        severity: SeverityEnum,
    ) -> None:
        """Create and publish one lane-scoped review card."""
        camera_config = self.config.cameras[camera]
        lane = self._lane_for_severity(severity)
        detections: dict[str, str] = {}
        sub_labels: dict[str, str] = {}
        zones: list[str] = []
        metadata = None

        if severity == SeverityEnum.loitering:
            source_objs = list(activity.categorized_objects["loitering"])
            metadata = activity.primary_loitering_metadata()
        elif severity == SeverityEnum.intrusion:
            source_objs = list(activity.categorized_objects["intrusion"])
            metadata = activity.primary_intrusion_metadata()
        elif severity == SeverityEnum.abandoned:
            source_objs = list(activity.categorized_objects["abandoned"])
            metadata = activity.primary_abandoned_metadata()
        elif severity == SeverityEnum.theft:
            source_objs = list(activity.categorized_objects["theft"])
            metadata = activity.primary_theft_metadata()
        elif severity == SeverityEnum.alert:
            source_objs = list(activity.categorized_objects["alerts"])
        else:
            source_objs = list(activity.categorized_objects["detections"])

        for obj in source_objs:
            if not obj["sub_label"]:
                detections[obj["id"]] = obj["label"]
            elif obj["sub_label"][0] in self.config.model.all_attributes:
                detections[obj["id"]] = obj["sub_label"][0]
            else:
                detections[obj["id"]] = f"{obj['label']}-verified"
                sub_labels[obj["id"]] = obj["sub_label"][0]
            for zone in obj.get("current_zones") or []:
                if zone not in zones:
                    zones.append(zone)

        if severity in (
            SeverityEnum.loitering,
            SeverityEnum.intrusion,
            SeverityEnum.abandoned,
            SeverityEnum.theft,
        ):
            primary = (metadata or {}).get("primary_object_id")
            behavior_zone = (metadata or {}).get("zone")
            # Card zone label must match the lane's zone — never mix the other
            # camera zone into intrusion/loitering/theft cards.
            if behavior_zone:
                zones = [behavior_zone]
            if primary and primary in detections:
                detections = {primary: detections[primary]}
                sub_labels = (
                    {primary: sub_labels[primary]} if primary in sub_labels else {}
                )
            elif primary:
                if severity == SeverityEnum.loitering:
                    lookup = activity.loitering_object_by_id
                elif severity == SeverityEnum.intrusion:
                    lookup = activity.intrusion_object_by_id
                elif severity == SeverityEnum.abandoned:
                    lookup = activity.abandoned_object_by_id
                else:
                    lookup = activity.theft_object_by_id
                obj = lookup(primary)
                if obj is not None:
                    detections = {primary: obj["label"]}
                    sub_labels = {}
                    if not behavior_zone:
                        zones = list(obj.get("current_zones") or [])
                    if severity == SeverityEnum.abandoned and metadata:
                        z = metadata.get("zone")
                        if z and z not in zones:
                            zones = [z]

        if not detections and severity == SeverityEnum.theft and metadata:
            primary = metadata.get("primary_object_id")
            behavior_zone = metadata.get("zone")
            if primary:
                detections = {primary: "person"}
                if behavior_zone:
                    zones = [behavior_zone]

        if not detections:
            return

        zone_name = ""
        if metadata:
            zone_name = str(metadata.get("zone") or "")
        if not zone_name and zones:
            zone_name = zones[0]

        allowed, metadata, sop_decision = self._apply_sop_policy(
            severity,
            camera,
            zone_name,
            metadata,
            detections=detections,
        )
        if not allowed:
            return

        start_ts = frame_time
        if severity == SeverityEnum.theft and metadata:
            associated_at = metadata.get("associated_at")
            if associated_at is not None:
                start_ts = associated_at

        segment = PendingReviewSegment(
            camera,
            start_ts,
            severity,
            detections,
            sub_labels=sub_labels,
            audio=set(),
            zones=zones,
            metadata=metadata,
        )
        self._set_lane(camera, lane, segment)

        if sop_decision is not None:
            get_sop_router().fire_webhooks(
                sop_decision,
                camera=camera,
                zone=zone_name,
                review_id=segment.id,
                metadata=metadata,
            )

        if severity == SeverityEnum.loitering:
            self._lock_loitering_to_primary(segment, activity)
            self._mark_loitering_cooldowns(
                activity,
                camera_config,
                frame_time,
                only_id=(metadata or {}).get("primary_object_id"),
            )
        elif severity == SeverityEnum.intrusion:
            self._lock_intrusion_to_primary(segment, activity)
        elif severity == SeverityEnum.abandoned:
            self._mark_abandoned_cooldowns(
                activity,
                camera_config,
                frame_time,
                only_id=(metadata or {}).get("primary_object_id"),
            )
            self._record_abandoned_timeline(
                camera, frame_time, source_objs, metadata
            )
        elif severity == SeverityEnum.theft:
            self._lock_theft_to_primary(segment, activity)
            self._mark_theft_cooldowns(
                activity,
                camera_config,
                frame_time,
                only_id=(metadata or {}).get("primary_object_id"),
            )

        try:
            yuv_frame = self.frame_manager.get(
                frame_name, camera_config.frame_shape_yuv
            )
            if yuv_frame is None:
                logger.debug(f"Failed to get frame {frame_name} from SHM")
                return
            segment.update_frame(
                camera_config,
                yuv_frame,
                self._frame_objects_for_segment(segment, activity),
            )
            self.frame_manager.close(frame_name)
            self._publish_segment_start(segment)
        except FileNotFoundError:
            return

    def _maybe_start_occupancy_segment(
        self,
        camera: str,
        frame_name: str,
        frame_time: float,
        objects: list,
        activity: ActiveObjects,
    ) -> None:
        """Open an Object Alert card when occupancy SOPs (max/min people) fire."""
        if self._get_lane(camera, self.LANE_DEFAULT):
            return
        camera_config = self.config.cameras[camera]
        if not camera_config.review.alerts.enabled:
            return

        zone_counts: dict[str, int] = {}
        persons: list[dict[str, Any]] = []
        for obj in objects:
            data = ActiveObjects._as_dict(obj)
            if data.get("label") != "person" or data.get("false_positive"):
                continue
            persons.append(data)
            for zone_name in data.get("current_zones") or []:
                zone_counts[zone_name] = zone_counts.get(zone_name, 0) + 1

        if not persons:
            return

        candidates: list[tuple[str, int]] = sorted(
            zone_counts.items(), key=lambda item: item[1], reverse=True
        )
        candidates.append(("", len(persons)))

        decision = None
        zone_name = ""
        count = len(persons)
        for zone_name, count in candidates:
            decision = get_sop_router().evaluate(
                "occupancy",
                camera,
                zone_name,
                labels=["person"],
                occupancy_count=count,
            )
            if decision.reason == "matched":
                break
        else:
            return

        cooldown_key = f"{camera}|{zone_name}"
        last = self._occupancy_last.get(cooldown_key)
        if last is not None and (frame_time - last) < 120:
            return

        metadata = decision.apply_to_metadata(
            {
                "module": "occupancy",
                "zone": zone_name,
                "occupancy_count": count,
            }
        )
        detections = {person["id"]: "person" for person in persons if person.get("id")}
        if not detections:
            return

        segment = PendingReviewSegment(
            camera,
            frame_time,
            SeverityEnum.alert,
            detections,
            {},
            [zone_name] if zone_name else [],
            set(),
            metadata=metadata,
        )
        self._set_lane(camera, self.LANE_DEFAULT, segment)
        self._occupancy_last[cooldown_key] = frame_time
        get_sop_router().fire_webhooks(
            decision,
            camera=camera,
            zone=zone_name,
            review_id=segment.id,
            metadata=metadata,
        )
        try:
            yuv_frame = self.frame_manager.get(
                frame_name, camera_config.frame_shape_yuv
            )
            if yuv_frame is None:
                return
            segment.update_frame(camera_config, yuv_frame, persons)
            self.frame_manager.close(frame_name)
            self._publish_segment_start(segment)
        except FileNotFoundError:
            return

    def _segment_has_loitering_candidate(
        self,
        segment: PendingReviewSegment,
        objects: list,
    ) -> bool:
        """True if any track on this card is pending/confirmed loitering."""
        tracked_ids = set(segment.detections.keys())
        if not tracked_ids:
            return False
        for obj in objects:
            if isinstance(obj, dict):
                oid = obj.get("id")
                pending = bool(obj.get("pending_loitering"))
                active = bool(obj.get("zone_loitering_active"))
                confirmed = bool(obj.get("zone_loitering_confirmed"))
            else:
                if hasattr(obj, "to_dict"):
                    try:
                        d = obj.to_dict()
                    except Exception:
                        continue
                    oid = d.get("id")
                    pending = bool(d.get("pending_loitering"))
                    active = bool(d.get("zone_loitering_active"))
                    confirmed = bool(d.get("zone_loitering_confirmed"))
                else:
                    data = getattr(obj, "obj_data", None) or {}
                    oid = data.get("id")
                    pending = bool(getattr(obj, "pending_loitering", False))
                    active = bool(getattr(obj, "zone_loitering_start", None))
                    confirmed = bool(getattr(obj, "zone_loitering_confirmed", None))
            if oid in tracked_ids and (pending or active or confirmed):
                return True
        return False

    def _primary_loitering_alive(
        self,
        sticky_id: str | None,
        objects: list,
        camera_config: CameraConfig,
    ) -> bool:
        """True while the locked person is in-zone OR still inside grace on that ID.

        Grace is per person-ID: a brief leave keeps dwell/confirmed on A.
        Person B (different ID) is never treated as alive for A's card.
        """
        if not sticky_id:
            return False

        loitering_zone_names = {
            name
            for name, zone in camera_config.zones.items()
            if getattr(zone.loitering, "enabled", False)
        }
        if not loitering_zone_names:
            return False

        for obj in objects:
            if isinstance(obj, dict):
                oid = obj.get("id")
                zones = set(obj.get("current_zones") or [])
                confirmed = set(obj.get("zone_loitering_confirmed") or [])
                pending = set(obj.get("zone_loitering_active") or [])
            else:
                data = getattr(obj, "obj_data", None) or {}
                oid = data.get("id")
                if oid is None and hasattr(obj, "to_dict"):
                    try:
                        d = obj.to_dict()
                        oid = d.get("id")
                        zones = set(d.get("current_zones") or [])
                        confirmed = set(d.get("zone_loitering_confirmed") or [])
                        pending = set(d.get("zone_loitering_active") or [])
                    except Exception:
                        continue
                else:
                    zones = set(getattr(obj, "current_zones", None) or [])
                    confirmed = set(getattr(obj, "zone_loitering_confirmed", None) or [])
                    pending = set(getattr(obj, "zone_loitering_start", None) or [])

            if oid != sticky_id:
                continue

            # Physically in a loitering zone
            if zones & loitering_zone_names:
                return True
            # Same ID still holding grace (dwell or confirmed not cleared yet)
            if (confirmed | pending) & loitering_zone_names:
                return True
            return False

        # Track ended / missing → grace cannot stick without the ID
        return False

    def _primary_intrusion_alive(
        self,
        sticky_id: str | None,
        objects: list,
        camera_config: CameraConfig,
    ) -> bool:
        """True while the locked person is latched / in an intrusion zone.

        Latch is per person-ID: brief leave holds on A only.
        Person B (different ID) is never treated as alive for A's card.
        """
        if not sticky_id:
            return False

        intrusion_zone_names = {
            name
            for name, zone in camera_config.zones.items()
            if getattr(zone.intrusion, "enabled", False)
        }
        if not intrusion_zone_names:
            return False

        for obj in objects:
            if isinstance(obj, dict):
                oid = obj.get("id")
                zones = set(obj.get("current_zones") or [])
                latched = set(obj.get("zone_intrusion_latched") or [])
            else:
                oid = None
                if hasattr(obj, "to_dict"):
                    try:
                        d = obj.to_dict()
                        oid = d.get("id")
                        zones = set(d.get("current_zones") or [])
                        latched = set(d.get("zone_intrusion_latched") or [])
                    except Exception:
                        continue
                else:
                    data = getattr(obj, "obj_data", None) or {}
                    oid = data.get("id")
                    zones = set(getattr(obj, "current_zones", None) or [])
                    latched = set(getattr(obj, "zone_intrusion_latched", None) or [])

            if oid != sticky_id:
                continue
            if zones & intrusion_zone_names:
                return True
            if latched & intrusion_zone_names:
                return True
            return False

        return False

    def _lock_intrusion_to_primary(
        self,
        segment: PendingReviewSegment,
        activity: ActiveObjects,
    ) -> None:
        """Hard-bind an intrusion card to a single person track ID."""
        sticky = (segment.metadata or {}).get("primary_object_id")
        if not sticky:
            meta = activity.primary_intrusion_metadata()
            if meta:
                segment.metadata = self._refresh_sop_metadata(segment, meta)
                sticky = (segment.metadata or {}).get("primary_object_id")
        if not sticky:
            return

        if segment.metadata is None:
            segment.metadata = {}
        segment.metadata["primary_object_id"] = sticky
        segment.metadata["intrusion_object_ids"] = [sticky]

        for det_id in list(segment.detections.keys()):
            if det_id != sticky:
                segment.detections.pop(det_id, None)
                segment.sub_labels.pop(det_id, None)

        if sticky not in segment.detections:
            obj = activity.intrusion_object_by_id(sticky)
            if obj is not None:
                if not obj.get("sub_label"):
                    segment.detections[sticky] = obj["label"]
                else:
                    segment.detections[sticky] = f"{obj['label']}-verified"

    def _lock_loitering_to_primary(
        self,
        segment: PendingReviewSegment,
        activity: ActiveObjects,
    ) -> None:
        """Hard-bind a loitering card to a single person track ID."""
        sticky = (segment.metadata or {}).get("primary_object_id")
        if not sticky:
            meta = activity.primary_loitering_metadata()
            if meta:
                segment.metadata = self._refresh_sop_metadata(segment, meta)
                sticky = (segment.metadata or {}).get("primary_object_id")
        if not sticky:
            return

        # Keep metadata IDs strictly single-person
        if segment.metadata:
            segment.metadata["primary_object_id"] = sticky
            segment.metadata["loitering_object_ids"] = [sticky]

        for det_id in list(segment.detections.keys()):
            if det_id != sticky:
                segment.detections.pop(det_id, None)
                segment.sub_labels.pop(det_id, None)

        # Ensure sticky detection entry exists when the object is known
        if sticky not in segment.detections:
            obj = activity.loitering_object_by_id(sticky)
            if obj is not None:
                if not obj.get("sub_label"):
                    segment.detections[sticky] = obj["label"]
                else:
                    segment.detections[sticky] = f"{obj['label']}-verified"
                    segment.sub_labels[sticky] = obj["sub_label"][0]

    def _lock_theft_to_primary(
        self,
        segment: PendingReviewSegment,
        activity: ActiveObjects,
    ) -> None:
        """Hard-bind a theft card to a single person track ID."""
        sticky = (segment.metadata or {}).get("primary_object_id")
        if not sticky:
            meta = activity.primary_theft_metadata()
            if meta:
                segment.metadata = self._refresh_sop_metadata(segment, meta)
                sticky = (segment.metadata or {}).get("primary_object_id")
        if not sticky:
            return

        if segment.metadata is None:
            segment.metadata = {}
        segment.metadata["primary_object_id"] = sticky
        segment.metadata["theft_object_ids"] = [sticky]

        for det_id in list(segment.detections.keys()):
            if det_id != sticky:
                segment.detections.pop(det_id, None)
                segment.sub_labels.pop(det_id, None)

        if sticky not in segment.detections:
            obj = activity.theft_object_by_id(sticky)
            if obj is not None:
                if not obj.get("sub_label"):
                    segment.detections[sticky] = obj["label"]
                else:
                    segment.detections[sticky] = f"{obj['label']}-verified"
                    segment.sub_labels[sticky] = obj["sub_label"][0]

    def _start_bound_loitering_segment(
        self,
        camera: str,
        frame_name: str,
        frame_time: float,
        activity: ActiveObjects,
        primary_id: str,
    ) -> None:
        """Open a new loitering card locked to one track (handoff from prior card)."""
        camera_config = self.config.cameras[camera]
        obj = activity.loitering_object_by_id(primary_id)
        meta = activity.metadata_for_loitering_id(primary_id)
        if obj is None or meta is None:
            return

        detections: dict[str, str] = {}
        sub_labels: dict[str, str] = {}
        if not obj.get("sub_label"):
            detections[primary_id] = obj["label"]
        elif obj["sub_label"][0] in self.config.model.all_attributes:
            detections[primary_id] = obj["sub_label"][0]
        else:
            detections[primary_id] = f"{obj['label']}-verified"
            sub_labels[primary_id] = obj["sub_label"][0]

        zones = list(obj.get("current_zones") or [])
        segment = PendingReviewSegment(
            camera,
            frame_time,
            SeverityEnum.loitering,
            detections,
            sub_labels=sub_labels,
            audio=set(),
            zones=zones,
            metadata=meta,
        )
        self._set_lane(camera, self.LANE_LOITERING, segment)
        self._mark_loitering_cooldowns(
            activity, camera_config, frame_time, only_id=primary_id
        )

        try:
            yuv_frame = self.frame_manager.get(
                frame_name, camera_config.frame_shape_yuv
            )
            if yuv_frame is None:
                logger.debug(f"Failed to get frame {frame_name} from SHM")
                return
            segment.update_frame(camera_config, yuv_frame, [obj])
            self.frame_manager.close(frame_name)
            self._publish_segment_start(segment)
        except FileNotFoundError:
            return

    def _frame_objects_for_segment(
        self,
        segment: PendingReviewSegment,
        activity: ActiveObjects,
    ) -> list:
        """Objects drawn on review thumbnails — sticky cards stay subject-only."""
        if segment.severity == SeverityEnum.loitering:
            sticky = (segment.metadata or {}).get("primary_object_id")
            if sticky:
                obj = activity.loitering_object_by_id(sticky)
                if obj is not None:
                    return [obj]
                keep = {sticky}
                return [o for o in activity.get_all_objects() if o["id"] in keep]
            objs = list(activity.categorized_objects["loitering"])
            return objs[:1] if objs else []
        if segment.severity == SeverityEnum.intrusion:
            sticky = (segment.metadata or {}).get("primary_object_id")
            if sticky:
                obj = activity.intrusion_object_by_id(sticky)
                if obj is not None:
                    return [obj]
                keep = {sticky}
                return [o for o in activity.get_all_objects() if o["id"] in keep]
            objs = list(activity.categorized_objects["intrusion"])
            return objs[:1] if objs else []
        if segment.severity == SeverityEnum.abandoned:
            sticky = (segment.metadata or {}).get("primary_object_id")
            if sticky:
                obj = activity.abandoned_object_by_id(sticky)
                if obj is not None:
                    return [obj]
                keep = {sticky}
                return [o for o in activity.get_all_objects() if o["id"] in keep]
            objs = list(activity.categorized_objects["abandoned"])
            return objs[:1] if objs else []
        if segment.severity == SeverityEnum.theft:
            sticky = (segment.metadata or {}).get("primary_object_id")
            if sticky:
                obj = activity.theft_object_by_id(sticky)
                if obj is not None:
                    return [obj]
                keep = {sticky}
                return [o for o in activity.get_all_objects() if o["id"] in keep]
            objs = list(activity.categorized_objects["theft"])
            return objs[:1] if objs else []
        return activity.get_all_objects()

    def _primary_abandoned_alive(
        self,
        sticky_id: str | None,
        objects: list,
    ) -> bool:
        if not sticky_id:
            return False
        for obj in objects:
            d = ActiveObjects._as_dict(obj)
            if d.get("id") == sticky_id and not d.get("false_positive"):
                return True
        return False

    def _mark_abandoned_cooldowns(
        self,
        activity: ActiveObjects,
        camera_config: CameraConfig,
        frame_time: float,
        only_id: str | None = None,
    ) -> None:
        for obj in activity.categorized_objects["abandoned"]:
            if only_id is not None and obj["id"] != only_id:
                continue
            verdict = activity.abandoned_verdicts.get(obj["id"])
            if not verdict or not verdict.accepted:
                continue
            self.abandoned_engine.mark_alerted(
                camera_config.name, verdict.zone, verdict.bag_id, frame_time
            )

    def _record_abandoned_timeline(
        self,
        camera: str,
        frame_time: float,
        source_objs: list[dict[str, Any]],
        metadata: dict[str, Any] | None,
    ) -> None:
        """Insert a timeline row when an abandoned review lane opens."""
        if not source_objs:
            return
        camera_config = self.config.cameras.get(camera)
        if camera_config is None:
            return
        obj = source_objs[0]
        zone = (metadata or {}).get("zone")
        zones = [zone] if zone else list(obj.get("current_zones") or [])
        box = obj.get("box") or [0, 0, 0, 0]
        region = obj.get("region") or box
        try:
            Timeline.insert(
                {
                    Timeline.timestamp: frame_time,
                    Timeline.camera: camera,
                    Timeline.source: "tracked_object",
                    Timeline.source_id: obj.get("id") or "",
                    Timeline.class_type: "abandoned",
                    Timeline.data: {
                        "box": to_relative_box(
                            camera_config.detect.width,
                            camera_config.detect.height,
                            box,
                        ),
                        "label": obj.get("label") or "suitcase",
                        "sub_label": obj.get("sub_label"),
                        "region": to_relative_box(
                            camera_config.detect.width,
                            camera_config.detect.height,
                            region,
                        ),
                        "attribute": "",
                        "score": obj.get("score") or 0,
                        "zones": zones,
                    },
                }
            ).execute()
        except Exception:
            logger.exception("Failed to record abandoned timeline entry")

    def _mark_loitering_cooldowns(
        self,
        activity: ActiveObjects,
        camera_config: CameraConfig,
        frame_time: float,
        only_id: str | None = None,
    ) -> None:
        for obj in activity.categorized_objects["loitering"]:
            if only_id is not None and obj["id"] != only_id:
                continue
            verdict = activity.loitering_verdicts.get(obj["id"])
            if not verdict or not verdict.accepted:
                continue
            identity = self.loitering_engine._identity_key(obj)
            self.loitering_engine.mark_alerted(
                camera_config.name, verdict.zone, identity, frame_time
            )

    def _mark_theft_cooldowns(
        self,
        activity: ActiveObjects,
        camera_config: CameraConfig,
        frame_time: float,
        only_id: str | None = None,
    ) -> None:
        for obj in activity.categorized_objects["theft"]:
            if only_id is not None and obj["id"] != only_id:
                continue
            verdict = activity.theft_verdicts.get(obj["id"])
            if not verdict or not verdict.accepted:
                continue
            self.theft_engine.mark_alerted(
                camera_config.name, verdict.zone, verdict.asset_label, frame_time
            )

    def run(self) -> None:
        while not self.stop_event.is_set():
            # check if there is an updated config
            updated_topics = self.config_subscriber.check_for_updates()

            if "record" in updated_topics:
                for camera in updated_topics["record"]:
                    self.forcibly_end_segment(camera)

            if "enabled" in updated_topics:
                for camera in updated_topics["enabled"]:
                    self.forcibly_end_segment(camera)

            (topic, data) = self.detection_subscriber.check_for_update(timeout=1)

            if not topic:
                continue

            if topic == DetectionTypeEnum.video.value:
                (
                    camera,
                    frame_name,
                    frame_time,
                    current_tracked_objects,
                    _,
                    _,
                ) = data
            elif topic == DetectionTypeEnum.audio.value:
                (
                    camera,
                    frame_time,
                    _,
                    audio_detections,
                ) = data
            elif topic == DetectionTypeEnum.api.value or DetectionTypeEnum.lpr.value:
                (
                    camera,
                    frame_time,
                    manual_info,
                ) = data

                if camera not in self.indefinite_events:
                    self.indefinite_events[camera] = {}

            if (
                not self.config.cameras[camera].enabled
                or not self.config.cameras[camera].record.enabled
            ):
                continue

            # Drop disabled default-lane cards; behavior lanes always stay eligible.
            default_seg = self._get_lane(camera, self.LANE_DEFAULT)
            if default_seg is not None:
                if (
                    default_seg.severity == SeverityEnum.alert
                    and not self.config.cameras[camera].review.alerts.enabled
                ) or (
                    default_seg.severity == SeverityEnum.detection
                    and not self.config.cameras[camera].review.detections.enabled
                ):
                    prev = default_seg.get_data(False)
                    self._publish_segment_end(default_seg, prev)

            active_segments = self._active_segments(camera)
            current_segment = self._get_lane(camera, self.LANE_DEFAULT)

            # Update every open lane independently (intrusion + loitering parallel)
            if topic == DetectionTypeEnum.video:
                for segment in list(active_segments):
                    # Skip if this lane was already ended by a prior iteration
                    if self._get_lane(
                        camera, self._lane_for_severity(segment.severity)
                    ) is not segment:
                        continue
                    self.update_existing_segment(
                        segment,
                        frame_name,
                        frame_time,
                        current_tracked_objects,
                    )
                # Always try to open missing lanes (e.g. loitering while
                # intrusion is already active on the same camera).
                self.check_if_new_segment(
                    camera,
                    frame_name,
                    frame_time,
                    current_tracked_objects,
                )
            elif current_segment is not None:
                if topic == DetectionTypeEnum.audio and len(audio_detections) > 0:
                    camera_config = self.config.cameras[camera]

                    for audio in audio_detections:
                        if (
                            audio in camera_config.review.alerts.labels
                            and camera_config.review.alerts.enabled
                        ):
                            current_segment.audio.add(audio)
                            current_segment.severity = SeverityEnum.alert
                            current_segment.last_alert_time = frame_time
                        elif (
                            camera_config.review.detections.labels is None
                            or audio in camera_config.review.detections.labels
                        ) and camera_config.review.detections.enabled:
                            current_segment.audio.add(audio)
                            current_segment.last_detection_time = frame_time
                elif topic == DetectionTypeEnum.api or topic == DetectionTypeEnum.lpr:
                    if manual_info["state"] == ManualEventState.complete:
                        current_segment.detections[manual_info["event_id"]] = (
                            manual_info["label"]
                        )
                        if (
                            topic == DetectionTypeEnum.api
                            and self.config.cameras[camera].review.alerts.enabled
                        ):
                            current_segment.severity = SeverityEnum.alert
                        elif (
                            topic == DetectionTypeEnum.lpr
                            and self.config.cameras[camera].review.detections.enabled
                        ):
                            current_segment.severity = SeverityEnum.detection
                        current_segment.last_alert_time = manual_info["end_time"]
                    elif manual_info["state"] == ManualEventState.start:
                        self.indefinite_events[camera][manual_info["event_id"]] = (
                            manual_info["label"]
                        )
                        current_segment.detections[manual_info["event_id"]] = (
                            manual_info["label"]
                        )
                        if (
                            topic == DetectionTypeEnum.api
                            and self.config.cameras[camera].review.alerts.enabled
                        ):
                            current_segment.severity = SeverityEnum.alert
                        elif (
                            topic == DetectionTypeEnum.lpr
                            and self.config.cameras[camera].review.detections.enabled
                        ):
                            current_segment.severity = SeverityEnum.detection

                        current_segment.last_alert_time = sys.maxsize
                        current_segment.last_detection_time = sys.maxsize
                    elif manual_info["state"] == ManualEventState.end:
                        event_id = manual_info["event_id"]

                        if event_id in self.indefinite_events[camera]:
                            self.indefinite_events[camera].pop(event_id)

                            if len(self.indefinite_events[camera]) == 0:
                                current_segment.last_alert_time = manual_info[
                                    "end_time"
                                ]
                                current_segment.last_detection_time = manual_info[
                                    "end_time"
                                ]
                        else:
                            logger.error(
                                f"Event with ID {event_id} has a set duration and can not be ended manually."
                            )
            else:
                if topic == DetectionTypeEnum.audio and len(audio_detections) > 0:
                    severity = None

                    camera_config = self.config.cameras[camera]
                    detections = set()

                    for audio in audio_detections:
                        if (
                            audio in camera_config.review.alerts.labels
                            and camera_config.review.alerts.enabled
                        ):
                            detections.add(audio)
                            severity = SeverityEnum.alert
                        elif (
                            camera_config.review.detections.labels is None
                            or audio in camera_config.review.detections.labels
                        ) and camera_config.review.detections.enabled:
                            detections.add(audio)

                            if not severity:
                                severity = SeverityEnum.detection

                    if severity:
                        audio_seg = PendingReviewSegment(
                            camera,
                            frame_time,
                            severity,
                            {},
                            {},
                            [],
                            detections,
                        )
                        self._set_lane(camera, self.LANE_DEFAULT, audio_seg)
                        self._publish_segment_start(audio_seg)
                elif topic == DetectionTypeEnum.api:
                    if self.config.cameras[camera].review.alerts.enabled:
                        api_seg = PendingReviewSegment(
                            camera,
                            frame_time,
                            SeverityEnum.alert,
                            {manual_info["event_id"]: manual_info["label"]},
                            {},
                            [],
                            set(),
                        )
                        self._set_lane(camera, self.LANE_DEFAULT, api_seg)

                        if manual_info["state"] == ManualEventState.start:
                            self.indefinite_events[camera][manual_info["event_id"]] = (
                                manual_info["label"]
                            )
                            api_seg.last_alert_time = sys.maxsize
                            api_seg.last_detection_time = sys.maxsize
                        elif manual_info["state"] == ManualEventState.complete:
                            api_seg.last_alert_time = manual_info["end_time"]
                            api_seg.last_detection_time = manual_info["end_time"]
                        self._publish_segment_start(api_seg)
                    else:
                        logger.warning(
                            f"Manual event API has been called for {camera}, but alerts are disabled. This manual event will not appear as an alert."
                        )
                elif topic == DetectionTypeEnum.lpr:
                    label = str(manual_info.get("label") or "car")
                    zone_name = ""
                    if isinstance(manual_info.get("zones"), list) and manual_info["zones"]:
                        zone_name = str(manual_info["zones"][0])
                    lpr_decision = get_sop_router().evaluate(
                        "lpr",
                        camera,
                        zone_name,
                        labels=[label],
                    )
                    if not lpr_decision.should_publish:
                        logger.info(
                            "SOP suppressed LPR event on %s (%s)",
                            camera,
                            lpr_decision.reason,
                        )
                    elif self.config.cameras[camera].review.detections.enabled:
                        lpr_meta = lpr_decision.apply_to_metadata(
                            {"module": "lpr", "object": label, "zone": zone_name}
                        )
                        lpr_seg = PendingReviewSegment(
                            camera,
                            frame_time,
                            SeverityEnum.detection,
                            {manual_info["event_id"]: label},
                            {},
                            [zone_name] if zone_name else [],
                            set(),
                            metadata=lpr_meta,
                        )
                        self._set_lane(camera, self.LANE_DEFAULT, lpr_seg)

                        if manual_info["state"] == ManualEventState.start:
                            self.indefinite_events[camera][manual_info["event_id"]] = (
                                label
                            )
                            lpr_seg.last_alert_time = sys.maxsize
                            lpr_seg.last_detection_time = sys.maxsize
                        elif manual_info["state"] == ManualEventState.complete:
                            lpr_seg.last_alert_time = manual_info["end_time"]
                            lpr_seg.last_detection_time = manual_info["end_time"]
                        get_sop_router().fire_webhooks(
                            lpr_decision,
                            camera=camera,
                            zone=zone_name,
                            review_id=lpr_seg.id,
                            metadata=lpr_meta,
                        )
                        self._publish_segment_start(lpr_seg)
                    else:
                        logger.warning(
                            f"Dedicated LPR camera API has been called for {camera}, but detections are disabled. LPR events will not appear as a detection."
                        )

        self.config_subscriber.stop()
        self.requestor.stop()
        self.detection_subscriber.stop()
        logger.info("Exiting review maintainer...")
