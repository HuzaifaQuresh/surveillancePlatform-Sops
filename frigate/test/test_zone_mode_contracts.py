"""Verify the three zone-mode contracts for ActiveObjects categorization."""

from types import SimpleNamespace

from frigate.behavior.loitering.engine import LoiteringEngine
from frigate.review.maintainer import ActiveObjects
from frigate.review.types import SeverityEnum


def _zone(intrusion=False, loitering=False, dwell=10, inertia=1):
    return SimpleNamespace(
        intrusion=SimpleNamespace(
            enabled=intrusion,
            inertia=inertia,
            objects=["person"],
            speed_threshold=None,
        ),
        loitering=SimpleNamespace(
            enabled=loitering,
            loitering_time=dwell,
            objects=["person"],
            grace_seconds=5,
            cooldown_seconds=0,
            min_score=0.5,
            min_path_points=0,
            max_displacement_ratio=1.0,
            zone_weight=0.25,
            after_hours_boost=False,
            business_hours_start=8,
            business_hours_end=18,
            identity_enabled=False,
            allow_identities=[],
            deny_identities=[],
            allow_mode="suppress",
            unknown_boost=False,
            adaptive_enabled=False,
            adaptive_busy_threshold=5,
            adaptive_lookback_seconds=3600,
            adaptive_suppress_info_when_busy=True,
            adaptive_cooldown_scale=1.5,
        ),
        filters={},
    )


def _cam(zones: dict):
    return SimpleNamespace(
        name="test_cam",
        zones=zones,
        detect=SimpleNamespace(stationary=SimpleNamespace(threshold=50), fps=5),
        review=SimpleNamespace(
            alerts=SimpleNamespace(enabled=True, labels=["person"], required_zones=[]),
            detections=SimpleNamespace(
                enabled=True, labels=["person"], required_zones=[], cutoff_time=15
            ),
        ),
    )


def _obj(**kwargs):
    base = {
        "id": "p1",
        "label": "person",
        "score": 0.9,
        "frame_time": 100.0,
        "motionless_count": 0,
        "position_changes": 0,  # brand-new track — must still allow intrusion
        "false_positive": False,
        "current_zones": [],
        "entered_zones": [],
        "pending_loitering": False,
        "zone_loitering_active": [],
        "zone_loitering_confirmed": [],
        "zone_loitering_dwell": {},
        "zone_intrusion_latched": [],
        "sub_label": None,
        "path_data": [],
    }
    base.update(kwargs)
    return base


def test_intrusion_only_instant():
    cam = _cam({"door": _zone(intrusion=True, loitering=False)})
    obj = _obj(
        current_zones=["door"],
        zone_intrusion_latched=["door"],
        entered_zones=["door"],
    )
    act = ActiveObjects(100.0, cam, [obj], LoiteringEngine())
    assert act.has_activity_category(SeverityEnum.intrusion)
    assert not act.has_activity_category(SeverityEnum.loitering)
    print("PASS intrusion_only_instant")


def test_loitering_only_waits_for_dwell():
    cam = _cam({"lobby": _zone(intrusion=False, loitering=True, dwell=10)})
    # Pending dwell — not confirmed yet
    pending = _obj(
        pending_loitering=True,
        zone_loitering_active=["lobby"],
        entered_zones=["lobby"],
        zone_loitering_dwell={"lobby": 3.0},
    )
    act = ActiveObjects(100.0, cam, [pending], LoiteringEngine())
    assert not act.has_activity_category(SeverityEnum.loitering)
    assert not act.has_activity_category(SeverityEnum.intrusion)

    # Dwell met + confirmed
    done = _obj(
        pending_loitering=False,
        current_zones=["lobby"],
        entered_zones=["lobby"],
        zone_loitering_confirmed=["lobby"],
        zone_loitering_dwell={"lobby": 10.5},
        position_changes=1,
        motionless_count=60,
        path_data=[((0.5, 0.5), 1.0)],
    )
    act2 = ActiveObjects(100.0, cam, [done], LoiteringEngine(), enforce_loitering_cooldown=False)
    assert act2.has_activity_category(SeverityEnum.loitering)
    assert not act2.has_activity_category(SeverityEnum.intrusion)
    print("PASS loitering_only_waits_for_dwell")


def test_both_parallel_same_camera():
    cam = _cam({"yard": _zone(intrusion=True, loitering=True, dwell=10)})
    # Just entered — intrusion yes, loitering no
    entered = _obj(
        current_zones=["yard"],
        zone_intrusion_latched=["yard"],
        entered_zones=["yard"],
        pending_loitering=True,
        zone_loitering_active=["yard"],
        zone_loitering_dwell={"yard": 1.0},
    )
    act = ActiveObjects(100.0, cam, [entered], LoiteringEngine())
    assert act.has_activity_category(SeverityEnum.intrusion)
    assert not act.has_activity_category(SeverityEnum.loitering)

    # After dwell — both lanes
    both = _obj(
        current_zones=["yard"],
        zone_intrusion_latched=["yard"],
        entered_zones=["yard"],
        zone_loitering_confirmed=["yard"],
        zone_loitering_dwell={"yard": 12.0},
        position_changes=2,
        motionless_count=60,
        path_data=[((0.5, 0.5), 1.0)],
    )
    act2 = ActiveObjects(100.0, cam, [both], LoiteringEngine(), enforce_loitering_cooldown=False)
    assert act2.has_activity_category(SeverityEnum.intrusion)
    assert act2.has_activity_category(SeverityEnum.loitering)
    print("PASS both_parallel_same_camera")


if __name__ == "__main__":
    test_intrusion_only_instant()
    test_loitering_only_waits_for_dwell()
    test_both_parallel_same_camera()
    print("ALL THREE MODE CONTRACTS PASSED")
