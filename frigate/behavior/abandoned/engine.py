"""Abandoned / unattended baggage engine (AOD).

Ports association + dwell rules from AOD/bag_detect.py onto Frigate tracks.
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

DEFAULT_BAG_LABELS = ("suitcase", "handbag", "backpack")
DEFAULT_PERSON_LABELS = ("person",)


class _DetectLike(Protocol):
    width: int | None
    height: int | None


class _CameraLike(Protocol):
    name: str
    zones: dict[str, Any]
    detect: _DetectLike


@dataclass
class AbandonedVerdict:
    accepted: bool
    zone: str
    bag_id: str = ""
    bag_label: str = ""
    alone_seconds: float = 0.0
    distance: float = 0.0
    nearest_person_id: str | None = None
    status: str = "unknown"  # carried | attended | unattended | abandoned
    reason_codes: list[str] = field(default_factory=list)
    alert_level: str = "elevated"

    def to_metadata(self) -> dict[str, Any]:
        return {
            "module": "abandoned",
            "zone": self.zone,
            "bag_id": self.bag_id,
            "bag_label": self.bag_label,
            "alone_seconds": round(self.alone_seconds, 1),
            "distance": round(self.distance, 1),
            "nearest_person_id": self.nearest_person_id,
            "status": self.status,
            "reason_codes": list(self.reason_codes),
            "alert_level": self.alert_level,
            "verified": self.accepted,
            "potential_threat_level": 2 if self.accepted else 0,
            "title": f"Abandoned {self.bag_label or 'bag'} in {self.zone}",
            "scene": (
                ", ".join(self.reason_codes)
                if self.reason_codes
                else "Unattended baggage detected"
            ),
            "primary_object_id": self.bag_id,
            "abandoned_object_ids": [self.bag_id] if self.bag_id else [],
        }


@dataclass
class _BagAloneState:
    alone_since: float | None = None
    last_seen: float = 0.0


class AbandonedEngine:
    """Per-process engine for bag–person association and abandoned alerts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # camera|zone|bag_id -> alone state
        self._alone: dict[str, _BagAloneState] = {}
        # camera|zone|bag_id -> last alert timestamp
        self._last_alert: dict[str, float] = {}

    @staticmethod
    def _state_key(camera: str, zone: str, bag_id: str) -> str:
        return f"{camera}|{zone}|{bag_id}"

    @staticmethod
    def box_iou(box1: list[float], box2: list[float]) -> float:
        x1 = max(box1[0], box2[0])
        y1 = max(box1[1], box2[1])
        x2 = min(box1[2], box2[2])
        y2 = min(box1[3], box2[3])
        intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        if intersection <= 0:
            return 0.0
        area1 = max(0.0, box1[2] - box1[0]) * max(0.0, box1[3] - box1[1])
        area2 = max(0.0, box2[2] - box2[0]) * max(0.0, box2[3] - box2[1])
        union = area1 + area2 - intersection
        return intersection / union if union > 0 else 0.0

    @classmethod
    def is_bag_carried_by_person(
        cls, bag_bbox: list[float], person_bbox: list[float], carry_iou: float
    ) -> bool:
        if cls.box_iou(bag_bbox, person_bbox) > carry_iou:
            return True
        bag_cx = (bag_bbox[0] + bag_bbox[2]) / 2
        bag_cy = (bag_bbox[1] + bag_bbox[3]) / 2
        px1, py1, px2, py2 = person_bbox
        return px1 <= bag_cx <= px2 and py1 <= bag_cy <= py2

    @staticmethod
    def person_to_bag_distance(person_box: list[float], bag_box: list[float]) -> float:
        foot_x = (person_box[0] + person_box[2]) / 2
        foot_y = person_box[3]
        bag_x = (bag_box[0] + bag_box[2]) / 2
        bag_y = (bag_box[1] + bag_box[3]) / 2
        return math.hypot(bag_x - foot_x, bag_y - foot_y)

    @staticmethod
    def scaled_distance_threshold(
        frame_width: int, frame_height: int, base_threshold: int
    ) -> float:
        frame_scale = min(frame_width, frame_height) / 1080.0
        return max(50.0, float(base_threshold) * max(frame_scale, 0.45))

    def find_attending_person(
        self,
        bag_bbox: list[float],
        person_tracks: list[dict[str, Any]],
        distance_threshold: float,
        carry_iou: float,
    ) -> tuple[dict[str, Any] | None, float]:
        nearest_person = None
        nearest_distance = float("inf")

        for person in person_tracks:
            person_box = person.get("box") or []
            if len(person_box) < 4:
                continue
            if self.is_bag_carried_by_person(bag_bbox, person_box, carry_iou):
                return person, 0.0
            distance = self.person_to_bag_distance(person_box, bag_bbox)
            if distance <= distance_threshold and distance < nearest_distance:
                nearest_distance = distance
                nearest_person = person

        if nearest_person is None:
            return None, nearest_distance
        return nearest_person, nearest_distance

    def in_cooldown(
        self, camera: str, zone: str, bag_id: str, cooldown_seconds: int, now: float
    ) -> bool:
        if cooldown_seconds <= 0:
            return False
        key = self._state_key(camera, zone, bag_id)
        with self._lock:
            last = self._last_alert.get(key)
        if last is None:
            return False
        return (now - last) < cooldown_seconds

    def mark_alerted(self, camera: str, zone: str, bag_id: str, now: float) -> None:
        key = self._state_key(camera, zone, bag_id)
        with self._lock:
            self._last_alert[key] = now

    def _reset_alone(self, key: str) -> None:
        with self._lock:
            self._alone.pop(key, None)

    def _advance_alone(self, key: str, now: float) -> float:
        with self._lock:
            state = self._alone.get(key)
            if state is None or state.alone_since is None:
                self._alone[key] = _BagAloneState(alone_since=now, last_seen=now)
                return 0.0
            state.last_seen = now
            return max(0.0, now - state.alone_since)

    def evaluate(
        self,
        bag: dict[str, Any],
        person_tracks: list[dict[str, Any]],
        camera_config: _CameraLike,
        zone_name: str,
        now: Optional[float] = None,
        enforce_cooldown: bool = True,
    ) -> AbandonedVerdict:
        zone = camera_config.zones.get(zone_name)
        if zone is None or not getattr(zone, "abandoned", None) or not zone.abandoned.enabled:
            return AbandonedVerdict(
                accepted=False, zone=zone_name, reason_codes=["zone_disabled"]
            )

        cfg = zone.abandoned
        try:
            from frigate.behavior.sop_router import get_sop_router

            sop_params = get_sop_router().get_effective_parameters(
                "abandoned", camera_config.name, zone_name
            )
        except Exception:
            sop_params = {}

        bag_id = str(bag.get("id") or "")
        bag_label = str(bag.get("label") or "")
        bag_bbox = list(bag.get("box") or [])
        frame_time = float(now if now is not None else bag.get("frame_time") or 0)
        key = self._state_key(camera_config.name, zone_name, bag_id)

        bag_labels = list(
            sop_params.get("bag_objects") or cfg.bag_objects or DEFAULT_BAG_LABELS
        )
        if bag_labels and bag_label not in bag_labels:
            return AbandonedVerdict(
                accepted=False,
                zone=zone_name,
                bag_id=bag_id,
                bag_label=bag_label,
                reason_codes=["label_mismatch"],
            )

        score = float(bag.get("score") or 0.0)
        min_bag_score = float(
            sop_params.get("min_bag_score", cfg.min_bag_score)
        )
        if score < min_bag_score:
            self._reset_alone(key)
            return AbandonedVerdict(
                accepted=False,
                zone=zone_name,
                bag_id=bag_id,
                bag_label=bag_label,
                reason_codes=["low_confidence"],
            )

        if len(bag_bbox) < 4:
            return AbandonedVerdict(
                accepted=False,
                zone=zone_name,
                bag_id=bag_id,
                bag_label=bag_label,
                reason_codes=["missing_bbox"],
            )

        width = int(camera_config.detect.width or 1920)
        height = int(camera_config.detect.height or 1080)
        base_distance = int(
            sop_params.get("distance_threshold", cfg.distance_threshold)
        )
        distance_threshold = self.scaled_distance_threshold(
            width, height, base_distance
        )
        carry_iou = float(
            sop_params.get("carry_iou", getattr(cfg, "carry_iou", 0.12) or 0.12)
        )
        person_labels = set(
            sop_params.get("person_objects")
            or cfg.person_objects
            or DEFAULT_PERSON_LABELS
        )
        persons = [
            p
            for p in person_tracks
            if (not person_labels or p.get("label") in person_labels)
            and not p.get("false_positive")
            and len(p.get("box") or []) >= 4
        ]

        for person in persons:
            if self.is_bag_carried_by_person(bag_bbox, person["box"], carry_iou):
                self._reset_alone(key)
                return AbandonedVerdict(
                    accepted=False,
                    zone=zone_name,
                    bag_id=bag_id,
                    bag_label=bag_label,
                    alone_seconds=0.0,
                    distance=0.0,
                    nearest_person_id=str(person.get("id") or ""),
                    status="carried",
                    reason_codes=["carried"],
                )

        nearest_person, nearest_distance = self.find_attending_person(
            bag_bbox, persons, distance_threshold, carry_iou
        )
        if nearest_person is not None:
            self._reset_alone(key)
            return AbandonedVerdict(
                accepted=False,
                zone=zone_name,
                bag_id=bag_id,
                bag_label=bag_label,
                alone_seconds=0.0,
                distance=float(nearest_distance),
                nearest_person_id=str(nearest_person.get("id") or ""),
                status="attended",
                reason_codes=["attended"],
            )

        alone_seconds = self._advance_alone(key, frame_time)
        required = float(sop_params.get("unattended_time", cfg.unattended_time))
        if alone_seconds < required:
            return AbandonedVerdict(
                accepted=False,
                zone=zone_name,
                bag_id=bag_id,
                bag_label=bag_label,
                alone_seconds=alone_seconds,
                distance=float(nearest_distance)
                if nearest_distance != float("inf")
                else -1.0,
                status="unattended",
                reason_codes=["dwell_incomplete"],
            )

        cooldown_seconds = int(
            sop_params.get("cooldown_seconds", cfg.cooldown_seconds or 0)
        )
        if enforce_cooldown and self.in_cooldown(
            camera_config.name,
            zone_name,
            bag_id,
            cooldown_seconds,
            frame_time,
        ):
            return AbandonedVerdict(
                accepted=False,
                zone=zone_name,
                bag_id=bag_id,
                bag_label=bag_label,
                alone_seconds=alone_seconds,
                status="abandoned",
                reason_codes=["cooldown"],
            )

        logger.debug(
            "Abandoned accepted camera=%s zone=%s bag=%s alone=%.1fs",
            camera_config.name,
            zone_name,
            bag_id,
            alone_seconds,
        )
        return AbandonedVerdict(
            accepted=True,
            zone=zone_name,
            bag_id=bag_id,
            bag_label=bag_label,
            alone_seconds=alone_seconds,
            distance=float(nearest_distance)
            if nearest_distance != float("inf")
            else -1.0,
            status="abandoned",
            reason_codes=["unattended_timeout"],
            alert_level="critical",
        )
