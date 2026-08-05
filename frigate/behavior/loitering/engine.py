"""Enterprise loitering verification and risk engine.

Frigate perception produces dwell *candidates*. This module decides whether
a candidate is a genuine loitering event worth alerting on.
"""

from __future__ import annotations

import logging
import math
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)


class _DetectLike(Protocol):
    width: int | None
    height: int | None
    stationary: Any


class _CameraLike(Protocol):
    name: str
    zones: dict[str, Any]
    detect: _DetectLike


@dataclass
class LoiteringVerdict:
    """Result of evaluating a loitering candidate."""

    accepted: bool
    zone: str
    dwell_seconds: float = 0.0
    risk_score: float = 0.0
    alert_level: str = "info"  # info | elevated | critical
    reason_codes: list[str] = field(default_factory=list)
    after_hours: bool = False
    identity: str = "unknown"
    adaptive_busy: bool = False

    def to_metadata(self) -> dict[str, Any]:
        return {
            "module": "loitering",
            "zone": self.zone,
            "dwell_seconds": round(self.dwell_seconds, 1),
            "risk_score": round(self.risk_score, 3),
            "alert_level": self.alert_level,
            "reason_codes": list(self.reason_codes),
            "verified": self.accepted,
            "after_hours": self.after_hours,
            "identity": self.identity,
            "adaptive_busy": self.adaptive_busy,
            # Map alert_level into GenAI-compatible threat levels for UI chips
            "potential_threat_level": {
                "info": 0,
                "elevated": 1,
                "critical": 2,
            }.get(self.alert_level, 0),
            "title": f"Loitering [{self.alert_level}] in {self.zone}",
            "scene": (
                ", ".join(self.reason_codes)
                if self.reason_codes
                else "Verified loitering"
            ),
        }


class LoiteringEngine:
    """Per-process engine for loitering verification, cooldown, identity, and adaptive policy."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key: camera|zone|identity -> last alert timestamp
        self._last_alert: dict[str, float] = {}
        # key: camera|zone -> deque of accept timestamps (adaptive pressure)
        self._accept_times: dict[str, deque[float]] = defaultdict(deque)

    @staticmethod
    def _identity_key(obj: dict[str, Any]) -> str:
        sub = obj.get("sub_label")
        if isinstance(sub, (list, tuple)) and sub:
            name = str(sub[0]).strip()
            return name if name else "unknown"
        if isinstance(sub, str) and sub.strip():
            return sub.strip()
        return "unknown"

    @staticmethod
    def _norm(name: str) -> str:
        return name.strip().lower()

    @staticmethod
    def _cooldown_key(camera: str, zone: str, identity: str) -> str:
        return f"{camera}|{zone}|{identity}"

    @staticmethod
    def _zone_key(camera: str, zone: str) -> str:
        return f"{camera}|{zone}"

    @staticmethod
    def _is_after_hours(cfg: Any, when: Optional[datetime] = None) -> bool:
        """Return True when local time is outside configured business hours."""
        if not getattr(cfg, "after_hours_boost", True):
            return False
        now = when or datetime.now()
        hour = now.hour
        start = int(getattr(cfg, "business_hours_start", 8))
        end = int(getattr(cfg, "business_hours_end", 18))
        if start == end:
            return False
        if start < end:
            return hour < start or hour >= end
        # Overnight business window e.g. 22-6
        return end <= hour < start

    def _zone_accept_count(self, camera: str, zone: str, now: float, lookback: int) -> int:
        key = self._zone_key(camera, zone)
        with self._lock:
            times = self._accept_times[key]
            cutoff = now - lookback
            while times and times[0] < cutoff:
                times.popleft()
            return len(times)

    def is_zone_busy(self, camera: str, zone: str, cfg: Any, now: float) -> bool:
        if not getattr(cfg, "adaptive_enabled", False):
            return False
        lookback = int(getattr(cfg, "adaptive_lookback_seconds", 3600) or 3600)
        threshold = int(getattr(cfg, "adaptive_busy_threshold", 5) or 5)
        return self._zone_accept_count(camera, zone, now, lookback) >= threshold

    def effective_cooldown(self, camera: str, zone: str, cfg: Any, now: float) -> int:
        base = int(getattr(cfg, "cooldown_seconds", 120) or 0)
        if base <= 0:
            return 0
        if self.is_zone_busy(camera, zone, cfg, now):
            scale = float(getattr(cfg, "adaptive_cooldown_scale", 1.5) or 1.5)
            return int(base * max(1.0, scale))
        return base

    def in_cooldown(
        self, camera: str, zone: str, identity: str, cooldown_seconds: int, now: float
    ) -> bool:
        if cooldown_seconds <= 0:
            return False
        key = self._cooldown_key(camera, zone, identity)
        with self._lock:
            last = self._last_alert.get(key)
        if last is None:
            return False
        return (now - last) < cooldown_seconds

    def mark_alerted(
        self, camera: str, zone: str, identity: str, now: float
    ) -> None:
        key = self._cooldown_key(camera, zone, identity)
        zkey = self._zone_key(camera, zone)
        with self._lock:
            self._last_alert[key] = now
            times = self._accept_times[zkey]
            times.append(now)
            # hard cap to avoid unbounded growth
            while len(times) > 500:
                times.popleft()

    @staticmethod
    def _path_displacement_ratio(
        obj: dict[str, Any], camera_config: _CameraLike
    ) -> float:
        """Return path span as a fraction of the frame diagonal (0..1+)."""
        path = obj.get("path_data") or []
        if len(path) < 2:
            return 0.0

        width = camera_config.detect.width or 1
        height = camera_config.detect.height or 1
        diagonal = math.hypot(width, height) or 1.0

        xs: list[float] = []
        ys: list[float] = []
        for point, _ts in path:
            try:
                xs.append(float(point[0]) * width)
                ys.append(float(point[1]) * height)
            except (TypeError, ValueError, IndexError):
                continue

        if len(xs) < 2:
            return 0.0

        span = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
        return span / diagonal

    def _identity_gate(
        self, cfg: Any, identity: str, reasons: list[str]
    ) -> tuple[bool, Optional[str], float]:
        """Apply allow/deny identity policy.

        Returns:
            (accepted_or_continue, reject_reason_or_None, risk_multiplier)
            reject_reason set => hard reject
            risk_multiplier applied later when scoring
        """
        if not getattr(cfg, "identity_enabled", False):
            return True, None, 1.0

        norm = self._norm(identity)
        allow = {self._norm(x) for x in (getattr(cfg, "allow_identities", None) or [])}
        deny = {self._norm(x) for x in (getattr(cfg, "deny_identities", None) or [])}
        allow_mode = str(getattr(cfg, "allow_mode", "suppress") or "suppress").lower()

        if norm in deny and norm != "unknown":
            reasons.append("identity_denied")
            return True, None, 1.0  # continue; risk forced critical later

        if norm in allow and norm != "unknown":
            if allow_mode == "downgrade":
                reasons.append("identity_allowed_soft")
                return True, None, 0.55
            reasons.append("identity_allowed")
            return False, "identity_allowed", 1.0

        if getattr(cfg, "unknown_boost", False) and (
            norm == "unknown" or not identity
        ):
            reasons.append("unknown_identity")

        return True, None, 1.0

    def evaluate(
        self,
        obj: dict[str, Any],
        camera_config: _CameraLike,
        zone_name: str,
        now: Optional[float] = None,
        enforce_cooldown: bool = True,
    ) -> LoiteringVerdict:
        """Verify a completed-dwell loitering candidate and score risk."""
        zone = camera_config.zones.get(zone_name)
        if zone is None or not zone.loitering.enabled:
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                reason_codes=["zone_disabled"],
            )

        cfg = zone.loitering
        frame_time = float(now if now is not None else obj.get("frame_time") or 0)
        # Prefer measured in-zone accumulated dwell from the tracker.
        dwell_map = obj.get("zone_loitering_dwell") or {}
        try:
            measured = float(dwell_map.get(zone_name) or 0)
        except (TypeError, ValueError):
            measured = 0.0
        required = float(cfg.loitering_time)
        identity = self._identity_key(obj)
        reasons: list[str] = []
        after_hours = self._is_after_hours(cfg)
        busy = self.is_zone_busy(camera_config.name, zone_name, cfg, frame_time)

        # Hard rule: never accept before configured in-zone dwell is met.
        # Dual-mode zones may be in current_zones for intrusion immediately;
        # that must not create a loitering alert early.
        if measured + 0.05 < required:
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=measured,
                reason_codes=["dwell_incomplete"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        dwell_seconds = measured

        score = float(obj.get("score") or 0.0)
        if score < cfg.min_score:
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                reason_codes=["low_confidence"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        path = obj.get("path_data") or []
        stationary_threshold = camera_config.detect.stationary.threshold or 50
        motionless = int(obj.get("motionless_count") or 0)
        is_stationary = motionless >= stationary_threshold

        if len(path) < cfg.min_path_points and not is_stationary:
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                reason_codes=["insufficient_path"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        displacement = self._path_displacement_ratio(obj, camera_config)
        if not is_stationary and displacement > cfg.max_displacement_ratio:
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                reason_codes=["walk_through"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        # Phase 5 — identity allow/deny before cooldown (allowed staff should not burn cooldown)
        ok, reject_reason, risk_mult = self._identity_gate(cfg, identity, reasons)
        if not ok:
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                reason_codes=[reject_reason or "identity_allowed"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        cooldown_seconds = self.effective_cooldown(
            camera_config.name, zone_name, cfg, frame_time
        )
        if busy and cooldown_seconds > int(getattr(cfg, "cooldown_seconds", 0) or 0):
            reasons.append("adaptive_cooldown")

        if enforce_cooldown and self.in_cooldown(
            camera_config.name, zone_name, identity, cooldown_seconds, frame_time
        ):
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                reason_codes=["cooldown"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        risk = 0.35
        reasons.append("dwell_met")

        zone_weight = float(getattr(cfg, "zone_weight", 0.25) or 0.0)
        risk += zone_weight * 0.40
        if zone_weight >= 0.5:
            reasons.append("high_risk_zone")
        else:
            reasons.append("zone_monitored")

        if is_stationary:
            risk += 0.12
            reasons.append("stationary")
        else:
            risk += 0.04
            reasons.append("active_presence")

        if score >= 0.8:
            risk += 0.08
            reasons.append("high_confidence")
        elif score >= cfg.min_score:
            risk += 0.04
            reasons.append("confidence_ok")

        if displacement <= 0.1:
            risk += 0.08
            reasons.append("stable_track")
        elif displacement <= cfg.max_displacement_ratio:
            risk += 0.04
            reasons.append("limited_movement")

        if after_hours:
            risk += 0.15
            reasons.append("after_hours")

        if "unknown_identity" in reasons:
            risk += 0.10

        deny = {
            self._norm(x) for x in (getattr(cfg, "deny_identities", None) or [])
        }
        forced_critical = (
            getattr(cfg, "identity_enabled", False)
            and self._norm(identity) in deny
            and self._norm(identity) != "unknown"
        )
        if forced_critical:
            risk = max(risk, 0.92)

        risk = min(risk * risk_mult, 1.0)

        if risk >= 0.85 or forced_critical:
            alert_level = "critical"
        elif risk >= 0.65:
            alert_level = "elevated"
        else:
            alert_level = "info"

        # Soft allowlist: never escalate above info
        if "identity_allowed_soft" in reasons:
            alert_level = "info"
            risk = min(risk, 0.55)

        # Hard gate: dwell alone is not enough — risk must meet configured floor.
        # Default 0.65 matches the elevated band described in the risk model.
        # Soft-allowlisted staff may still alert at info below the floor.
        min_risk = float(getattr(cfg, "min_risk_score", 0.65) or 0.0)
        if (
            risk + 1e-6 < min_risk
            and not forced_critical
            and "identity_allowed_soft" not in reasons
        ):
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                risk_score=risk,
                alert_level=alert_level,
                reason_codes=reasons + ["risk_below_threshold"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=busy,
            )

        # Phase 6 — when zone is busy, drop info-level noise
        if (
            busy
            and alert_level == "info"
            and getattr(cfg, "adaptive_suppress_info_when_busy", True)
        ):
            return LoiteringVerdict(
                accepted=False,
                zone=zone_name,
                dwell_seconds=dwell_seconds,
                risk_score=risk,
                alert_level=alert_level,
                reason_codes=reasons + ["adaptive_busy_suppress"],
                after_hours=after_hours,
                identity=identity,
                adaptive_busy=True,
            )

        if busy:
            reasons.append("adaptive_busy")

        verdict = LoiteringVerdict(
            accepted=True,
            zone=zone_name,
            dwell_seconds=dwell_seconds,
            risk_score=risk,
            alert_level=alert_level,
            reason_codes=reasons,
            after_hours=after_hours,
            identity=identity,
            adaptive_busy=busy,
        )
        logger.debug(
            "Loitering accepted camera=%s zone=%s track=%s identity=%s risk=%.2f level=%s reasons=%s",
            camera_config.name,
            zone_name,
            obj.get("id"),
            identity,
            risk,
            alert_level,
            reasons,
        )
        return verdict
