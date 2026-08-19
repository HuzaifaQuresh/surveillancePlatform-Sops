"""Enterprise theft / asset-removal verification engine.

Frigate perception detects people and protected assets. This module associates
them, confirms carry + exit / missing-object evidence, and decides whether a
theft review card is warranted.
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _centroid(box: list[float] | tuple[float, ...]) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _score(obj: dict[str, Any]) -> float:
    try:
        return float(obj.get("top_score") or obj.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


@dataclass
class TheftVerdict:
    """Result of evaluating a theft candidate."""

    accepted: bool
    zone: str
    person_id: str
    asset_id: str
    asset_label: str
    risk_score: float = 0.0
    alert_level: str = "info"  # info | elevated | critical
    reason_codes: list[str] = field(default_factory=list)
    after_hours: bool = False
    stage: str = "idle"
    associated_at: float | None = None

    def to_metadata(self) -> dict[str, Any]:
        return {
            "module": "theft",
            "zone": self.zone,
            "person_id": self.person_id,
            "asset_id": self.asset_id,
            "asset_label": self.asset_label,
            "object": self.asset_label,
            "risk_score": round(self.risk_score, 3),
            "alert_level": self.alert_level,
            "reason_codes": list(self.reason_codes),
            "verified": self.accepted,
            "after_hours": self.after_hours,
            "stage": self.stage,
            "potential_threat_level": {
                "info": 0,
                "elevated": 1,
                "critical": 2,
            }.get(self.alert_level, 0),
            "title": f"Theft [{self.alert_level}] — {self.asset_label}",
            "scene": (
                ", ".join(self.reason_codes)
                if self.reason_codes
                else "Verified asset removal"
            ),
            "primary_object_id": self.person_id,
            "associated_at": self.associated_at,
        }


@dataclass
class _PairState:
    camera: str
    zone: str
    person_id: str
    asset_id: str
    asset_label: str
    near_frames: int = 0
    associated_at: float | None = None
    carry_since: float | None = None
    missing_since: float | None = None
    last_person_centroid: tuple[float, float] | None = None
    last_asset_centroid: tuple[float, float] | None = None
    asset_seen_in_home: bool = False
    asset_in_home: bool = False
    stage: str = "idle"


@dataclass
class _AssetMemory:
    """Last-known presence of a protected asset in its home zone."""

    zone: str
    label: str
    last_seen: float
    centroid: tuple[float, float]
    object_id: str


class TheftEngine:
    """Per-process engine for person↔asset association and theft decisions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key: camera|zone|person|asset -> PairState
        self._pairs: dict[str, _PairState] = {}
        # key: camera|zone|label -> AssetMemory (inventory presence)
        self._assets: dict[str, _AssetMemory] = {}
        # key: camera|zone|asset_label -> last alert ts
        self._last_alert: dict[str, float] = {}

    @staticmethod
    def _pair_key(camera: str, zone: str, person_id: str, asset_id: str) -> str:
        return f"{camera}|{zone}|{person_id}|{asset_id}"

    @staticmethod
    def _asset_key(camera: str, zone: str, label: str) -> str:
        return f"{camera}|{zone}|{label}"

    @staticmethod
    def _cooldown_key(camera: str, zone: str, asset_label: str) -> str:
        return f"{camera}|{zone}|{asset_label}"

    def process(
        self,
        camera_config: Any,
        objects: list[dict[str, Any]],
        frame_time: float,
        enforce_cooldown: bool = True,
    ) -> dict[str, TheftVerdict]:
        """Evaluate all theft zones for this camera frame.

        Returns mapping of person_id -> accepted TheftVerdict (at most one
        highest-risk verdict per person).
        """
        accepted: dict[str, TheftVerdict] = {}
        camera = camera_config.name
        frame_diag = self._frame_diagonal(camera_config)

        with self._lock:
            for zone_name, zone in (camera_config.zones or {}).items():
                theft_cfg = getattr(zone, "theft", None)
                if theft_cfg is None or not theft_cfg.enabled:
                    continue

                try:
                    from frigate.behavior.sop_router import get_sop_router

                    sop_params = get_sop_router().get_effective_parameters(
                        "theft", camera, zone_name
                    )
                except Exception:
                    sop_params = {}

                actors = list(
                    sop_params.get("objects") or theft_cfg.objects or ["person"]
                )
                assets = list(sop_params.get("assets") or theft_cfg.assets or [])
                if not assets:
                    continue

                min_score = float(sop_params.get("min_score", theft_cfg.min_score))
                persons = [
                    o
                    for o in objects
                    if o.get("label") in actors
                    and not o.get("false_positive")
                    and _score(o) >= min_score
                ]
                asset_objs = [
                    o
                    for o in objects
                    if o.get("label") in assets
                    and not o.get("false_positive")
                    and _score(o) >= min_score
                ]

                # Inventory: remember assets currently inside the home zone.
                for asset in asset_objs:
                    if self._point_in_zone(asset, zone, zone_name):
                        box = asset.get("box") or [0, 0, 0, 0]
                        self._assets[self._asset_key(camera, zone_name, asset["label"])] = (
                            _AssetMemory(
                                zone=zone_name,
                                label=asset["label"],
                                last_seen=frame_time,
                                centroid=_centroid(box),
                                object_id=asset["id"],
                            )
                        )

                assoc_ratio = float(
                    sop_params.get(
                        "association_distance_ratio",
                        theft_cfg.association_distance_ratio,
                    )
                )
                max_dist = assoc_ratio * frame_diag
                association_inertia = int(
                    sop_params.get(
                        "association_inertia", theft_cfg.association_inertia
                    )
                )
                carry_confirm_seconds = float(
                    sop_params.get(
                        "carry_confirm_seconds", theft_cfg.carry_confirm_seconds
                    )
                )
                missing_verify_seconds = float(
                    sop_params.get(
                        "missing_verify_seconds", theft_cfg.missing_verify_seconds
                    )
                )
                suppress_zones = list(
                    sop_params.get("suppress_zones")
                    or theft_cfg.suppress_zones
                    or []
                )
                active_keys: set[str] = set()

                for person in persons:
                    p_box = person.get("box") or [0, 0, 0, 0]
                    p_c = _centroid(p_box)
                    person_zones = set(person.get("current_zones") or [])

                    # Suppress checkout / staff workflows.
                    if suppress_zones and (person_zones & set(suppress_zones)):
                        continue

                    for asset in asset_objs:
                        a_box = asset.get("box") or [0, 0, 0, 0]
                        a_c = _centroid(a_box)
                        dist = _distance(p_c, a_c)
                        key = self._pair_key(camera, zone_name, person["id"], asset["id"])
                        active_keys.add(key)
                        state = self._pairs.get(key)
                        if state is None:
                            state = _PairState(
                                camera=camera,
                                zone=zone_name,
                                person_id=person["id"],
                                asset_id=asset["id"],
                                asset_label=asset["label"],
                            )
                            self._pairs[key] = state

                        near = dist <= max_dist
                        asset_in_home = self._point_in_zone(asset, zone, zone_name)
                        state.asset_in_home = asset_in_home
                        if asset_in_home:
                            state.asset_seen_in_home = True

                        if near:
                            state.near_frames += 1
                        else:
                            state.near_frames = max(0, state.near_frames - 1)

                        # ASSOCIATE
                        if (
                            state.associated_at is None
                            and state.near_frames >= association_inertia
                            and (asset_in_home or state.asset_seen_in_home)
                        ):
                            state.associated_at = frame_time
                            state.stage = "associated"

                        # CARRY — correlated motion while near
                        if state.associated_at is not None and near:
                            moved = False
                            if (
                                state.last_person_centroid is not None
                                and state.last_asset_centroid is not None
                            ):
                                p_move = _distance(p_c, state.last_person_centroid)
                                a_move = _distance(a_c, state.last_asset_centroid)
                                # Both moved a bit in the same update window
                                if p_move > frame_diag * 0.01 and a_move > frame_diag * 0.008:
                                    moved = True
                            if not asset_in_home and state.asset_seen_in_home:
                                moved = True
                            if moved:
                                if state.carry_since is None:
                                    state.carry_since = frame_time
                                state.stage = "carrying"
                            elif state.carry_since is not None:
                                # keep carry once confirmed for a short hold
                                pass

                        # EXIT / MISSING
                        if state.associated_at is not None:
                            exit_zones = list(
                                sop_params.get("exit_zones")
                                or theft_cfg.exit_zones
                                or []
                            )
                            in_exit = bool(
                                exit_zones and (person_zones & set(exit_zones))
                            )
                            left_home = (
                                state.asset_seen_in_home and not asset_in_home
                            )
                            carrying = (
                                state.carry_since is not None
                                and (frame_time - state.carry_since)
                                >= carry_confirm_seconds
                            )
                            if carrying or left_home or in_exit:
                                if state.missing_since is None:
                                    state.missing_since = frame_time
                                state.stage = "missing_verify" if left_home else "exiting"

                        state.last_person_centroid = p_c
                        state.last_asset_centroid = a_c

                        verdict = self._decide(
                            state,
                            theft_cfg,
                            frame_time,
                            enforce_cooldown=enforce_cooldown,
                            in_exit=bool(
                                (
                                    sop_params.get("exit_zones")
                                    or theft_cfg.exit_zones
                                )
                                and (
                                    person_zones
                                    & set(
                                        sop_params.get("exit_zones")
                                        or theft_cfg.exit_zones
                                        or []
                                    )
                                )
                            ),
                            sop_params=sop_params,
                        )
                        if verdict.accepted:
                            prev = accepted.get(person["id"])
                            if prev is None or verdict.risk_score >= prev.risk_score:
                                accepted[person["id"]] = verdict

                    # Also handle "asset track lost while carrying" via inventory
                    for mem_key, mem in list(self._assets.items()):
                        if not mem_key.startswith(f"{camera}|{zone_name}|"):
                            continue
                        # Find pairs for this person+label that lost the asset track
                        matching_assets = [
                            a for a in asset_objs if a.get("label") == mem.label
                        ]
                        if matching_assets:
                            continue
                        # Asset label missing entirely from frame
                        for key, state in list(self._pairs.items()):
                            if (
                                state.camera != camera
                                or state.zone != zone_name
                                or state.person_id != person["id"]
                                or state.asset_label != mem.label
                            ):
                                continue
                            if state.associated_at is None:
                                continue
                            if state.missing_since is None:
                                state.missing_since = frame_time
                            state.stage = "missing_verify"
                            verdict = self._decide(
                                state,
                                theft_cfg,
                                frame_time,
                                enforce_cooldown=enforce_cooldown,
                                in_exit=bool(
                                    (
                                        sop_params.get("exit_zones")
                                        or theft_cfg.exit_zones
                                    )
                                    and (
                                        person_zones
                                        & set(
                                            sop_params.get("exit_zones")
                                            or theft_cfg.exit_zones
                                            or []
                                        )
                                    )
                                ),
                                sop_params=sop_params,
                            )
                            if verdict.accepted:
                                prev = accepted.get(person["id"])
                                if prev is None or verdict.risk_score >= prev.risk_score:
                                    accepted[person["id"]] = verdict

                # Evaluate ongoing pairs for missing/exiting, even if the person has left the frame
                person_ids = {p["id"] for p in persons}
                for key, state in list(self._pairs.items()):
                    if state.camera != camera or state.zone != zone_name:
                        continue
                    if state.person_id in person_ids:
                        continue
                    if state.missing_since is None:
                        continue

                    verdict = self._decide(
                        state,
                        theft_cfg,
                        frame_time,
                        enforce_cooldown=enforce_cooldown,
                        in_exit=False,
                        sop_params=sop_params,
                    )
                    if verdict.accepted:
                        prev = accepted.get(state.person_id)
                        if prev is None or verdict.risk_score >= prev.risk_score:
                            accepted[state.person_id] = verdict

                # Prune stale pairs for this zone
                stale = [
                    k
                    for k, s in self._pairs.items()
                    if s.camera == camera
                    and s.zone == zone_name
                    and k not in active_keys
                    and s.stage in ("idle", "associated")
                ]
                for k in stale:
                    # Keep carrying pairs a bit even if association flickers
                    state = self._pairs[k]
                    if state.carry_since is None:
                        del self._pairs[k]

        return accepted

    def mark_alerted(
        self,
        camera: str,
        zone: str,
        asset_label: str,
        now: float,
    ) -> None:
        with self._lock:
            self._last_alert[self._cooldown_key(camera, zone, asset_label)] = now

    def _decide(
        self,
        state: _PairState,
        theft_cfg: Any,
        frame_time: float,
        *,
        enforce_cooldown: bool,
        in_exit: bool,
        sop_params: dict[str, Any] | None = None,
    ) -> TheftVerdict:
        params = sop_params or {}
        reasons: list[str] = []
        if state.associated_at is not None:
            reasons.append("person_asset_associated")
        if state.carry_since is not None:
            reasons.append("carry_confirmed")
        if in_exit:
            reasons.append("exit_zone")
        if state.missing_since is not None:
            reasons.append("asset_missing_from_home")

        carry_confirm_seconds = float(
            params.get("carry_confirm_seconds", theft_cfg.carry_confirm_seconds)
        )
        missing_verify_seconds = float(
            params.get("missing_verify_seconds", theft_cfg.missing_verify_seconds)
        )
        carry_confirmed = (
            state.carry_since is not None
            and (frame_time - state.carry_since) >= carry_confirm_seconds
        )

        missing_ok = (
            state.missing_since is not None
            and (frame_time - state.missing_since) >= missing_verify_seconds
        )
        
        # Exit zone is valid evidence ONLY if the asset was carried by the person
        # or if the asset has left its home zone. If the asset remains in its home
        # zone, a person walking to the exit is simple walking activity, NOT theft.
        asset_left_home = state.asset_seen_in_home and not state.asset_in_home
        exit_ok = in_exit and (carry_confirmed or asset_left_home)

        evidence = missing_ok or exit_ok

        after_hours = self._is_after_hours(theft_cfg)
        risk = float(params.get("zone_weight", theft_cfg.zone_weight))
        if state.associated_at is not None:
            risk += 0.15
        if carry_confirmed:
            risk += 0.25
        if missing_ok:
            risk += 0.25
        if exit_ok:
            risk += 0.2
        after_hours_boost = bool(
            params.get("after_hours_boost", theft_cfg.after_hours_boost)
        )
        if after_hours and after_hours_boost:
            risk += 0.15
            reasons.append("after_hours")
        risk = min(1.0, risk)

        if risk >= 0.85:
            level = "critical"
        elif risk >= 0.65:
            level = "elevated"
        else:
            level = "info"

        min_risk = float(params.get("min_risk_score", theft_cfg.min_risk_score))
        accepted = bool(
            state.associated_at is not None
            and (carry_confirmed or missing_ok or asset_left_home)
            and evidence
            and risk + 1e-6 >= min_risk
        )

        if accepted and enforce_cooldown:
            cd_key = self._cooldown_key(state.camera, state.zone, state.asset_label)
            last = self._last_alert.get(cd_key)
            cooldown_seconds = float(
                params.get("cooldown_seconds", theft_cfg.cooldown_seconds)
            )
            if last is not None and (frame_time - last) < cooldown_seconds:
                accepted = False
                reasons.append("cooldown")

        if accepted:
            state.stage = "alerted"

        return TheftVerdict(
            accepted=accepted,
            zone=state.zone,
            person_id=state.person_id,
            asset_id=state.asset_id,
            asset_label=state.asset_label,
            risk_score=risk,
            alert_level=level,
            reason_codes=reasons,
            after_hours=after_hours,
            stage=state.stage,
            associated_at=state.associated_at,
        )

    @staticmethod
    def _frame_diagonal(camera_config: Any) -> float:
        try:
            w = float(camera_config.detect.width or 640)
            h = float(camera_config.detect.height or 480)
        except Exception:
            w, h = 640.0, 480.0
        return math.hypot(w, h) or 800.0

    @staticmethod
    def _point_in_zone(obj: dict[str, Any], zone: Any, zone_name: str | None = None) -> bool:
        """True if object is inside the zone (membership or polygon test)."""
        if zone_name and zone_name in set(obj.get("current_zones") or []):
            return True
        contour = getattr(zone, "contour", None)
        if contour is None or getattr(contour, "size", 0) == 0:
            return False
        try:
            import cv2

            box = obj.get("box") or [0, 0, 0, 0]
            bottom = (int((box[0] + box[2]) / 2), int(box[3]))
            center = (int((box[0] + box[2]) / 2), int((box[1] + box[3]) / 2))
            if cv2.pointPolygonTest(contour, bottom, False) >= 0:
                return True
            if cv2.pointPolygonTest(contour, center, False) >= 0:
                return True
            return False
        except Exception:
            return False

    @staticmethod
    def _is_after_hours(theft_cfg: Any) -> bool:
        hour = datetime.now().hour
        start = int(getattr(theft_cfg, "business_hours_start", 8))
        end = int(getattr(theft_cfg, "business_hours_end", 18))
        if start == end:
            return False
        if start < end:
            return not (start <= hour < end)
        # overnight window
        return end <= hour < start
