"""Unit tests for the enterprise loitering verification engine."""

from types import SimpleNamespace

from frigate.behavior.loitering.engine import LoiteringEngine


def _camera(loitering_kwargs=None):
    loitering = SimpleNamespace(
        enabled=True,
        loitering_time=15,
        grace_seconds=5,
        cooldown_seconds=120,
        min_score=0.5,
        min_path_points=3,
        max_displacement_ratio=0.35,
        objects=[],
        zone_weight=0.25,
        min_risk_score=0.65,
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
    )
    if loitering_kwargs:
        for k, v in loitering_kwargs.items():
            setattr(loitering, k, v)

    zone = SimpleNamespace(loitering=loitering)
    detect = SimpleNamespace(width=1920, height=1080, stationary=SimpleNamespace(threshold=50))
    return SimpleNamespace(
        name="cam1",
        zones={"lobby": zone},
        detect=detect,
    )


def _obj(**overrides):
    base = {
        "id": "t1",
        "label": "person",
        "score": 0.9,
        "frame_time": 1000.0,
        "motionless_count": 60,
        "path_data": [((0.5, 0.5), 1.0), ((0.51, 0.5), 2.0), ((0.52, 0.5), 3.0)],
        "sub_label": None,
        "zone_loitering_confirmed": ["lobby"],
        "zone_loitering_dwell": {"lobby": 15.0},
    }
    base.update(overrides)
    return base


def test_accepts_stationary_high_confidence():
    engine = LoiteringEngine()
    verdict = engine.evaluate(_obj(), _camera(), "lobby", now=1000.0)
    assert verdict.accepted
    assert verdict.alert_level in ("info", "elevated", "critical")
    assert "dwell_met" in verdict.reason_codes


def test_rejects_before_dwell_time():
    engine = LoiteringEngine()
    verdict = engine.evaluate(
        _obj(
            zone_loitering_confirmed=[],
            zone_loitering_dwell={"lobby": 2.0},
        ),
        _camera(),
        "lobby",
        now=1000.0,
    )
    assert not verdict.accepted
    assert "dwell_incomplete" in verdict.reason_codes


def test_rejects_low_confidence():
    engine = LoiteringEngine()
    verdict = engine.evaluate(_obj(score=0.2), _camera(), "lobby", now=1000.0)
    assert not verdict.accepted
    assert verdict.reason_codes == ["low_confidence"]


def test_rejects_walk_through():
    engine = LoiteringEngine()
    # Large path span across frame, not stationary
    path = [((0.05, 0.1), 1.0), ((0.5, 0.5), 2.0), ((0.95, 0.9), 3.0)]
    verdict = engine.evaluate(
        _obj(motionless_count=0, path_data=path, score=0.9),
        _camera(),
        "lobby",
        now=1000.0,
    )
    assert not verdict.accepted
    assert "walk_through" in verdict.reason_codes


def test_cooldown_blocks_new_alert_only():
    engine = LoiteringEngine()
    cam = _camera()
    obj = _obj()
    first = engine.evaluate(obj, cam, "lobby", now=1000.0, enforce_cooldown=True)
    assert first.accepted
    engine.mark_alerted("cam1", "lobby", "unknown", 1000.0)

    blocked = engine.evaluate(obj, cam, "lobby", now=1010.0, enforce_cooldown=True)
    assert not blocked.accepted
    assert "cooldown" in blocked.reason_codes

    # Ongoing segment may skip cooldown enforcement
    ongoing = engine.evaluate(obj, cam, "lobby", now=1010.0, enforce_cooldown=False)
    assert ongoing.accepted


def test_allowlist_suppresses():
    engine = LoiteringEngine()
    cam = _camera(
        {
            "identity_enabled": True,
            "allow_identities": ["Ali", "Sara"],
            "allow_mode": "suppress",
        }
    )
    verdict = engine.evaluate(
        _obj(sub_label=("ali", 0.95)), cam, "lobby", now=1000.0
    )
    assert not verdict.accepted
    assert "identity_allowed" in verdict.reason_codes


def test_allowlist_downgrade():
    engine = LoiteringEngine()
    cam = _camera(
        {
            "identity_enabled": True,
            "allow_identities": ["staff"],
            "allow_mode": "downgrade",
            "zone_weight": 0.8,
        }
    )
    verdict = engine.evaluate(
        _obj(sub_label=("staff", 0.9)), cam, "lobby", now=1000.0
    )
    assert verdict.accepted
    assert verdict.alert_level == "info"
    assert "identity_allowed_soft" in verdict.reason_codes


def test_denylist_forces_critical():
    engine = LoiteringEngine()
    cam = _camera(
        {
            "identity_enabled": True,
            "deny_identities": ["watchlist_person"],
            "zone_weight": 0.1,
        }
    )
    verdict = engine.evaluate(
        _obj(sub_label=("Watchlist_Person", 0.9)), cam, "lobby", now=1000.0
    )
    assert verdict.accepted
    assert verdict.alert_level == "critical"
    assert "identity_denied" in verdict.reason_codes
    assert verdict.identity == "Watchlist_Person"


def test_rejects_below_min_risk_score():
    engine = LoiteringEngine()
    # Low zone weight + non-stationary limited movement keeps risk under 0.65
    path = [((0.45, 0.5), 1.0), ((0.5, 0.5), 2.0), ((0.55, 0.52), 3.0)]
    verdict = engine.evaluate(
        _obj(motionless_count=0, path_data=path, score=0.55),
        _camera({"zone_weight": 0.0, "min_risk_score": 0.65, "min_path_points": 1}),
        "lobby",
        now=1000.0,
    )
    assert not verdict.accepted
    assert "risk_below_threshold" in verdict.reason_codes
    assert verdict.risk_score < 0.65


def test_adaptive_suppresses_info_when_busy():
    engine = LoiteringEngine()
    cam = _camera(
        {
            "adaptive_enabled": True,
            "adaptive_busy_threshold": 2,
            "adaptive_lookback_seconds": 3600,
            "adaptive_suppress_info_when_busy": True,
            "zone_weight": 0.0,  # keep risk in info band
            "min_risk_score": 0.0,  # allow info-level so adaptive gate is tested
            "after_hours_boost": False,
        }
    )
    # Seed pressure
    engine.mark_alerted("cam1", "lobby", "a", 900.0)
    engine.mark_alerted("cam1", "lobby", "b", 950.0)

    verdict = engine.evaluate(_obj(), cam, "lobby", now=1000.0)
    # Either accepted elevated+ OR suppressed as adaptive_busy
    if verdict.accepted:
        assert verdict.alert_level in ("elevated", "critical")
    else:
        assert "adaptive_busy_suppress" in verdict.reason_codes
