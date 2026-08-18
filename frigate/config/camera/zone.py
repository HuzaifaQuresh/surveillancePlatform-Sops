# this uses the base model because the color is an extra attribute
import logging
from typing import Any, Optional, Union

import numpy as np
from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator

from .objects import FilterConfig

# merged: keep both legacy and new names to preserve API compatibility
__all__ = [
    "ZoneConfig",
    "IntrusionConfig",
    "LoiteringConfig",
    "AbandonedConfig",
    "TheftConfig",
]

logger = logging.getLogger(__name__)


class IntrusionConfig(BaseModel):
    enabled: bool = Field(
        default=False,
        title="Enable immediate intrusion alerts for this zone.",
    )
    inertia: int = Field(
        default=3,
        title="Number of consecutive frames required for intrusion entry.",
        gt=0,
    )
    speed_threshold: Optional[float] = Field(
        default=None,
        ge=0.1,
        title="Minimum speed to trigger intrusion.",
    )
    objects: Union[str, list[str]] = Field(
        default_factory=list,
        title="Objects that trigger intrusion.",
    )

    @field_validator("objects", mode="before")
    @classmethod
    def validate_objects(cls, v):
        if isinstance(v, str) and "," not in v:
            return [v]

        return v


class LoiteringConfig(BaseModel):
    enabled: bool = Field(
        default=False,
        title="Enable loitering alerts for this zone.",
    )
    loitering_time: int = Field(
        default=15,
        ge=1,
        title="Seconds an object must loiter in the zone before becoming a candidate.",
    )
    objects: Union[str, list[str]] = Field(
        default_factory=list,
        title="Objects that trigger loitering.",
    )
    grace_seconds: int = Field(
        default=5,
        ge=0,
        title="Seconds outside the zone before dwell time resets (tracker gap tolerance).",
    )
    cooldown_seconds: int = Field(
        default=120,
        ge=0,
        title="Minimum seconds between loitering alerts for the same camera+zone.",
    )
    min_score: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        title="Minimum detection confidence required to accept a loitering alert.",
    )
    min_path_points: int = Field(
        default=3,
        ge=0,
        title="Minimum path samples required unless the object is stationary.",
    )
    max_displacement_ratio: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        title="Reject walk-throughs whose path spans more than this fraction of the frame diagonal.",
    )
    zone_weight: float = Field(
        default=0.25,
        ge=0.0,
        le=1.0,
        title="Risk contribution for this zone's criticality (higher = more critical area).",
    )
    min_risk_score: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        title=(
            "Minimum risk score required after dwell to accept a loitering alert. "
            "Matches alert bands: info < 0.65, elevated >= 0.65, critical >= 0.85."
        ),
    )
    after_hours_boost: bool = Field(
        default=True,
        title="Increase risk score outside business hours.",
    )
    business_hours_start: int = Field(
        default=8,
        ge=0,
        le=23,
        title="Business hours start (local hour, 0-23).",
    )
    business_hours_end: int = Field(
        default=18,
        ge=0,
        le=23,
        title="Business hours end (local hour, 0-23). Supports overnight windows when start > end.",
    )
    # Phase 5 — identity (face sub_label) policy
    identity_enabled: bool = Field(
        default=False,
        title="Apply face/identity allow and deny lists to loitering verification.",
    )
    allow_identities: list[str] = Field(
        default_factory=list,
        title="Recognized identities (face names) that are trusted in this zone.",
    )
    deny_identities: list[str] = Field(
        default_factory=list,
        title="Recognized identities on the watchlist for this zone.",
    )
    allow_mode: str = Field(
        default="suppress",
        title="How to handle allow-listed identities: suppress | downgrade.",
    )
    unknown_boost: bool = Field(
        default=False,
        title="Increase risk when the person is unrecognized (unknown / no face).",
    )
    # Phase 6 — adaptive thresholds
    adaptive_enabled: bool = Field(
        default=False,
        title="Adapt cooldown and low-risk suppression based on recent zone pressure.",
    )
    adaptive_busy_threshold: int = Field(
        default=5,
        ge=1,
        title="Accepted loitering alerts in the lookback window that mark the zone as busy.",
    )
    adaptive_lookback_seconds: int = Field(
        default=3600,
        ge=60,
        title="Rolling window (seconds) used for adaptive busy detection.",
    )
    adaptive_suppress_info_when_busy: bool = Field(
        default=True,
        title="When busy, suppress info-level loitering (elevated/critical only).",
    )
    adaptive_cooldown_scale: float = Field(
        default=1.5,
        ge=1.0,
        le=5.0,
        title="Multiply cooldown while the zone is busy.",
    )

    @field_validator("objects", mode="before")
    @classmethod
    def validate_objects(cls, v):
        if isinstance(v, str) and "," not in v:
            return [v]

        return v

    @field_validator("allow_identities", "deny_identities", mode="before")
    @classmethod
    def validate_identity_lists(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            if not v.strip():
                return []
            return [p.strip() for p in v.split(",") if p.strip()]
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()]
        return []

    @field_validator("allow_mode", mode="before")
    @classmethod
    def validate_allow_mode(cls, v):
        mode = str(v or "suppress").strip().lower()
        if mode not in ("suppress", "downgrade"):
            return "suppress"
        return mode


class AbandonedConfig(BaseModel):
    """Unattended / abandoned baggage detection for a zone (AOD)."""

    enabled: bool = Field(
        default=False,
        title="Enable abandoned bag alerts for this zone.",
    )
    bag_objects: Union[str, list[str]] = Field(
        default_factory=lambda: ["suitcase", "handbag", "backpack"],
        title="Bag / luggage labels that can trigger abandoned alerts.",
    )
    person_objects: Union[str, list[str]] = Field(
        default_factory=lambda: ["person"],
        title="Person labels used for owner association.",
    )
    distance_threshold: int = Field(
        default=100,
        ge=10,
        title="Max person-foot to bag-center distance (px at ~1080p) to count as attended.",
    )
    unattended_time: float = Field(
        default=5.0,
        ge=0.5,
        title="Seconds a bag must remain unattended before an abandoned alert.",
    )
    cooldown_seconds: int = Field(
        default=120,
        ge=0,
        title="Minimum seconds between abandoned alerts for the same camera+zone+bag id.",
    )
    min_bag_score: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        title="Minimum bag detection confidence required to accept an abandoned alert.",
    )
    carry_iou: float = Field(
        default=0.12,
        ge=0.0,
        le=1.0,
        title="IoU between bag and person boxes that counts as carried.",
    )

    @field_validator("bag_objects", "person_objects", mode="before")
    @classmethod
    def validate_object_lists(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            if "," in v:
                return [p.strip() for p in v.split(",") if p.strip()]
            return [v] if v.strip() else []
        return v


class TheftConfig(BaseModel):
    """Hybrid theft / asset-removal detection for a protected zone."""

    enabled: bool = Field(
        default=False,
        title="Enable theft / asset-removal detection for this zone.",
    )
    objects: Union[str, list[str]] = Field(
        default_factory=lambda: ["person"],
        title="Actor labels that can steal (usually person).",
    )
    assets: Union[str, list[str]] = Field(
        default_factory=list,
        title="Protected object labels that may be stolen.",
    )
    exit_zones: list[str] = Field(
        default_factory=list,
        title="Zone names that count as exit / removal destinations.",
    )
    association_inertia: int = Field(
        default=5,
        ge=1,
        title="Consecutive frames person must stay near asset to associate.",
    )
    association_distance_ratio: float = Field(
        default=0.18,
        ge=0.02,
        le=1.0,
        title="Max person–asset center distance as a fraction of frame diagonal.",
    )
    carry_confirm_seconds: float = Field(
        default=2.0,
        ge=0.0,
        title="Seconds of correlated person+asset motion required to confirm carry.",
    )
    missing_verify_seconds: float = Field(
        default=5.0,
        ge=0.0,
        title="Seconds the asset must stay missing from the home zone before alert.",
    )
    cooldown_seconds: int = Field(
        default=120,
        ge=0,
        title="Minimum seconds between theft alerts for the same camera+zone+asset.",
    )
    min_score: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        title="Minimum detection confidence for person and asset.",
    )
    zone_weight: float = Field(
        default=0.4,
        ge=0.0,
        le=1.0,
        title="Risk contribution for this zone's criticality.",
    )
    min_risk_score: float = Field(
        default=0.55,
        ge=0.0,
        le=1.0,
        title="Minimum risk score required to accept a theft alert.",
    )
    after_hours_boost: bool = Field(
        default=True,
        title="Increase risk score outside business hours.",
    )
    business_hours_start: int = Field(default=8, ge=0, le=23)
    business_hours_end: int = Field(default=18, ge=0, le=23)
    suppress_zones: list[str] = Field(
        default_factory=list,
        title="If person is in any of these zones while carrying, suppress theft.",
    )

    @field_validator("objects", "assets", mode="before")
    @classmethod
    def validate_label_lists(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            if "," not in v:
                return [v] if v.strip() else []
            return [p.strip() for p in v.split(",") if p.strip()]
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()]
        return []

    @field_validator("exit_zones", "suppress_zones", mode="before")
    @classmethod
    def validate_zone_lists(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            if not v.strip():
                return []
            return [p.strip() for p in v.split(",") if p.strip()]
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()]
        return []


class ZoneConfig(BaseModel):
    friendly_name: Optional[str] = Field(
        None, title="Zone friendly name used in the Frigate UI."
    )
    filters: dict[str, FilterConfig] = Field(
        default_factory=dict, title="Zone filters."
    )
    coordinates: Union[str, list[str]] = Field(
        title="Coordinates polygon for the defined zone."
    )
    distances: Optional[Union[str, list[str]]] = Field(
        default_factory=list,
        title="Real-world distances for the sides of quadrilateral for the defined zone.",
    )
    # Deprecated root-level keys for backward compatibility
    inertia: int = Field(
        default=3,
        title="Number of consecutive frames required for object to be considered present in the zone.",
        gt=0,
    )
    loitering_time: int = Field(
        default=0,
        ge=0,
        title="Number of seconds that an object must loiter to be considered in the zone.",
    )
    speed_threshold: Optional[float] = Field(
        default=None,
        ge=0.1,
        title="Minimum speed value for an object to be considered in the zone.",
    )
    objects: Union[str, list[str]] = Field(
        default_factory=list,
        title="List of objects that can trigger the zone.",
    )
    # Decoupled modules
    intrusion: IntrusionConfig = Field(default_factory=IntrusionConfig)
    loitering: LoiteringConfig = Field(default_factory=LoiteringConfig)
    abandoned: AbandonedConfig = Field(default_factory=AbandonedConfig)
    theft: TheftConfig = Field(default_factory=TheftConfig)
    _color: Optional[tuple[int, int, int]] = PrivateAttr()
    _contour: np.ndarray = PrivateAttr()

    @property
    def color(self) -> tuple[int, int, int]:
        return self._color

    @property
    def contour(self) -> np.ndarray:
        return self._contour

    def get_formatted_name(self, zone_name: str) -> str:
        """Return the friendly name if set, otherwise return a formatted version of the zone name."""
        if self.friendly_name:
            return self.friendly_name
        return zone_name.replace("_", " ").title()

    @field_validator("objects", mode="before")
    @classmethod
    def validate_objects(cls, v):
        if isinstance(v, str) and "," not in v:
            return [v]

        return v

    @field_validator("distances", mode="before")
    @classmethod
    def validate_distances(cls, v):
        if v is None:
            return None

        if isinstance(v, str):
            distances = list(map(str, map(float, v.split(","))))
        elif isinstance(v, list):
            distances = [str(float(val)) for val in v]
        else:
            raise ValueError("Invalid type for distances")

        if len(distances) != 4:
            raise ValueError("distances must have exactly 4 values")

        return distances

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_flat_params(cls, data: Any) -> Any:
        """Map legacy flat zone params into nested intrusion/loitering configs."""
        if not isinstance(data, dict):
            return data

        legacy_objects = data.get("objects", [])
        if legacy_objects is None:
            legacy_objects = []

        legacy_inertia = data.get("inertia", 3)
        if legacy_inertia is None:
            legacy_inertia = 3
        legacy_loitering_time = data.get("loitering_time", 0) or 0

        # --- Intrusion ---
        # Legacy: zone entry was immediate unless loitering_time gated it
        intrusion = data.get("intrusion")
        if intrusion is None:
            data["intrusion"] = {
                "enabled": legacy_loitering_time <= 0 and legacy_inertia > 0,
                "inertia": legacy_inertia,
                "speed_threshold": data.get("speed_threshold"),
                "objects": legacy_objects,
            }
        elif isinstance(intrusion, dict):
            if "inertia" not in intrusion and "inertia" in data:
                intrusion["inertia"] = legacy_inertia
            if "speed_threshold" not in intrusion and "speed_threshold" in data:
                intrusion["speed_threshold"] = data["speed_threshold"]
            if "objects" not in intrusion and "objects" in data:
                intrusion["objects"] = legacy_objects
            data["intrusion"] = intrusion

        # --- Loitering ---
        loitering = data.get("loitering")
        if loitering is None:
            data["loitering"] = {
                "enabled": legacy_loitering_time > 0,
                "loitering_time": legacy_loitering_time if legacy_loitering_time > 0 else 15,
                "objects": legacy_objects,
            }
        elif isinstance(loitering, dict):
            if "loitering_time" not in loitering and "loitering_time" in data:
                loitering["loitering_time"] = (
                    legacy_loitering_time if legacy_loitering_time > 0 else 15
                )
            if "objects" not in loitering and "objects" in data:
                loitering["objects"] = legacy_objects
            if "enabled" not in loitering and "loitering_time" in data:
                loitering["enabled"] = legacy_loitering_time > 0
            data["loitering"] = loitering

        return data

    def __init__(self, **config):
        super().__init__(**config)

        self._color = config.get("color", (0, 0, 0))
        self._contour = config.get("contour", np.array([]))

    def generate_contour(self, frame_shape: tuple[int, int]):
        coordinates = self.coordinates

        # masks and zones are saved as relative coordinates
        # we know if any points are > 1 then it is using the
        # old native resolution coordinates
        if isinstance(coordinates, list):
            explicit = any(p.split(",")[0] > "1.0" for p in coordinates)
            try:
                self._contour = np.array(
                    [
                        (
                            [int(p.split(",")[0]), int(p.split(",")[1])]
                            if explicit
                            else [
                                int(float(p.split(",")[0]) * frame_shape[1]),
                                int(float(p.split(",")[1]) * frame_shape[0]),
                            ]
                        )
                        for p in coordinates
                    ]
                )
            except ValueError:
                raise ValueError(
                    f"Invalid coordinates found in configuration file. Coordinates must be relative (between 0-1): {coordinates}"
                )

            if explicit:
                self.coordinates = ",".join(
                    [
                        f"{round(int(p.split(',')[0]) / frame_shape[1], 3)},{round(int(p.split(',')[1]) / frame_shape[0], 3)}"
                        for p in coordinates
                    ]
                )
        elif isinstance(coordinates, str):
            points = coordinates.split(",")
            explicit = any(p > "1.0" for p in points)
            try:
                self._contour = np.array(
                    [
                        (
                            [int(points[i]), int(points[i + 1])]
                            if explicit
                            else [
                                int(float(points[i]) * frame_shape[1]),
                                int(float(points[i + 1]) * frame_shape[0]),
                            ]
                        )
                        for i in range(0, len(points), 2)
                    ]
                )
            except ValueError:
                raise ValueError(
                    f"Invalid coordinates found in configuration file. Coordinates must be relative (between 0-1): {coordinates}"
                )

            if explicit:
                self.coordinates = ",".join(
                    [
                        f"{round(int(points[i]) / frame_shape[1], 3)},{round(int(points[i + 1]) / frame_shape[0], 3)}"
                        for i in range(0, len(points), 2)
                    ]
                )
        else:
            self._contour = np.array([])
