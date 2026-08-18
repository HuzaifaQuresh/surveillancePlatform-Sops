"""Unit tests for the enterprise theft verification engine."""

import unittest
from types import SimpleNamespace
from frigate.behavior.theft.engine import TheftEngine


def _camera(theft_kwargs=None):
    theft = SimpleNamespace(
        enabled=True,
        objects=["person"],
        assets=["backpack", "laptop"],
        exit_zones=["exit_door"],
        suppress_zones=["checkout"],
        association_inertia=3,
        association_distance_ratio=0.2,
        carry_confirm_seconds=2.0,
        missing_verify_seconds=3.0,
        cooldown_seconds=60,
        min_score=0.5,
        zone_weight=0.4,
        min_risk_score=0.55,
        after_hours_boost=False,
        business_hours_start=8,
        business_hours_end=18,
    )
    if theft_kwargs:
        for k, v in theft_kwargs.items():
            setattr(theft, k, v)

    zone = SimpleNamespace(theft=theft)
    detect = SimpleNamespace(width=1000, height=1000)
    return SimpleNamespace(
        name="cam1",
        zones={"safe_zone": zone},
        detect=detect,
    )


def _person(object_id="p1", x=100, y=100, score=0.9, current_zones=None):
    return {
        "id": object_id,
        "label": "person",
        "score": score,
        "box": [x - 20, y - 20, x + 20, y + 20],  # centroid is (x, y)
        "current_zones": current_zones or ["safe_zone"],
    }


def _asset(object_id="a1", x=120, y=120, label="laptop", score=0.9, current_zones=None):
    return {
        "id": object_id,
        "label": label,
        "score": score,
        "box": [x - 10, y - 10, x + 10, y + 10],  # centroid is (x, y)
        "current_zones": current_zones or ["safe_zone"],
    }


class TestTheftEngine(unittest.TestCase):
    def test_person_asset_association(self):
        """Test that a person and asset become associated when close over inertia frames."""
        engine = TheftEngine()
        cam = _camera()

        # Frame 1: Person and asset close (distance = 28.28, frame diagonal is ~1414, ratio = 0.02 < 0.2)
        # However, they must stay close for association_inertia (3) frames.
        objects = [
            _person(x=100, y=100),
            _asset(x=120, y=120),
        ]
        verdicts = engine.process(cam, objects, frame_time=1.0)
        assert not verdicts  # No accepted theft alerts yet

        # Frame 2: Still close
        verdicts = engine.process(cam, objects, frame_time=2.0)
        assert not verdicts

        # Frame 3: Association inertia met
        verdicts = engine.process(cam, objects, frame_time=3.0)
        assert not verdicts  # Associated, but not carrying/exiting yet

        # Verify state internal structure
        pair_key = engine._pair_key("cam1", "safe_zone", "p1", "a1")
        assert pair_key in engine._pairs
        assert engine._pairs[pair_key].associated_at == 3.0
        assert engine._pairs[pair_key].stage == "associated"

    def test_carry_and_exit_alert(self):
        """Test that carrying an asset to an exit zone triggers a theft alert."""
        engine = TheftEngine()
        cam = _camera()

        # Step 1: Associate
        for t in [1.0, 2.0, 3.0]:
            objects = [_person(x=100, y=100), _asset(x=120, y=120)]
            engine.process(cam, objects, frame_time=t)

        # Step 2: Correlated motion / carrying outside home zone
        # Both move to exit area, asset is not in home zone anymore
        objects = [
            _person(x=500, y=500),
            _asset(x=510, y=510, current_zones=[]),
        ]
        engine.process(cam, objects, frame_time=4.0)

        # Confirm carry_confirm_seconds (2s: from t=4.0 to t=6.0)
        objects = [
            _person(x=505, y=505),
            _asset(x=515, y=515, current_zones=[]),
        ]
        engine.process(cam, objects, frame_time=6.0)

        # Step 3: Enter exit zone
        # Person carrying goes to exit_door zone
        objects = [
            _person(x=800, y=800, current_zones=["exit_door"]),
            _asset(x=810, y=810, current_zones=[]),
        ]
        verdicts = engine.process(cam, objects, frame_time=7.0)

        assert "p1" in verdicts
        assert verdicts["p1"].accepted
        assert verdicts["p1"].alert_level == "critical"  # base 0.4 + carry 0.25 + exit 0.2 = 0.85 (critical)
        assert "carry_confirmed" in verdicts["p1"].reason_codes
        assert "exit_zone" in verdicts["p1"].reason_codes

    def test_missing_asset_alert(self):
        """Test that an asset missing from its home zone triggers an alert after missing_verify_seconds."""
        engine = TheftEngine()
        cam = _camera()

        # Step 1: Associate
        for t in [1.0, 2.0, 3.0]:
            objects = [_person(x=100, y=100), _asset(x=120, y=120)]
            engine.process(cam, objects, frame_time=t)

        # Step 2: Start carrying (asset leaves home zone, moves with person)
        objects = [
            _person(x=300, y=300),
            _asset(x=310, y=310, current_zones=[]),
        ]
        engine.process(cam, objects, frame_time=4.0)
        engine.process(cam, objects, frame_time=6.0)  # Carry confirmed (t=4.0 to t=6.0 is 2s)

        # Step 3: Asset goes missing (not detected in frame at all)
        # Person is still seen, but asset is missing from safe_zone
        objects = [
            _person(x=400, y=400),
        ]
        # Should not alert immediately (missing_verify_seconds = 3.0)
        verdicts = engine.process(cam, objects, frame_time=7.0)
        assert not verdicts

        # After 3 seconds (t=7.0 + 3.0 = 10.0)
        verdicts = engine.process(cam, objects, frame_time=10.0)
        assert "p1" in verdicts
        assert verdicts["p1"].accepted
        assert "asset_missing_from_home" in verdicts["p1"].reason_codes

    def test_association_and_missing_alert_no_carry(self):
        """Test that if association happens and the asset disappears, alert triggers without carry confirmation."""
        engine = TheftEngine()
        cam = _camera()

        # Step 1: Associate
        for t in [1.0, 2.0, 3.0]:
            objects = [_person(x=100, y=100), _asset(x=120, y=120)]
            engine.process(cam, objects, frame_time=t)

        # Step 2: Asset immediately goes missing from frame (occluded or lost track before carry confirmed)
        objects = [
            _person(x=150, y=150),
        ]
        # Should not alert immediately (missing_verify_seconds = 3.0)
        verdicts = engine.process(cam, objects, frame_time=4.0)
        assert not verdicts

        # After 3 seconds (t=4.0 + 3.0 = 7.0)
        verdicts = engine.process(cam, objects, frame_time=7.0)
        assert "p1" in verdicts
        assert verdicts["p1"].accepted
        assert "asset_missing_from_home" in verdicts["p1"].reason_codes

    def test_suppress_zone_blocks_alert(self):
        """Test that if the person enters a suppression zone, the theft alert is blocked."""
        engine = TheftEngine()
        cam = _camera()

        # Associate
        for t in [1.0, 2.0, 3.0]:
            objects = [_person(x=100, y=100), _asset(x=120, y=120)]
            engine.process(cam, objects, frame_time=t)

        # Carry & move to exit but also checkout zone (suppress zone)
        objects = [
            _person(x=800, y=800, current_zones=["exit_door", "checkout"]),
            _asset(x=810, y=810, current_zones=[]),
        ]
        # Simulate carry and exit
        engine.process(cam, objects, frame_time=4.0)
        verdicts = engine.process(cam, objects, frame_time=6.0)

        assert not verdicts  # Suppressed because of checkout zone

    def test_cooldown_blocks_repeated_alerts(self):
        """Test that cooldown blocks repeated alerts for the same camera, zone, and asset."""
        engine = TheftEngine()
        cam = _camera()

        # Associate
        for t in [1.0, 2.0, 3.0]:
            objects = [_person(x=100, y=100), _asset(x=120, y=120)]
            engine.process(cam, objects, frame_time=t)

        # First alert trigger
        objects = [
            _person(x=800, y=800, current_zones=["exit_door"]),
            _asset(x=810, y=810, current_zones=[]),
        ]
        engine.process(cam, objects, frame_time=4.0)
        verdicts = engine.process(cam, objects, frame_time=6.0)
        assert verdicts["p1"].accepted

        # Mark alerted
        engine.mark_alerted("cam1", "safe_zone", "laptop", 6.0)

        # Try to trigger again shortly after (at t=10.0, cooldown is 60s)
        # Setup new person and asset pairing
        for t in [10.0, 11.0, 12.0]:
            objects = [_person("p2", x=100, y=100), _asset("a2", x=120, y=120)]
            engine.process(cam, objects, frame_time=t)

        objects = [
            _person("p2", x=800, y=800, current_zones=["exit_door"]),
            _asset("a2", x=810, y=810, current_zones=[]),
        ]
        engine.process(cam, objects, frame_time=13.0)
        verdicts = engine.process(cam, objects, frame_time=15.0)

        # Should be blocked by cooldown
        assert not verdicts

    def test_simple_walking_activity_no_alert(self):
        """Test that a person walking past an asset to an exit while the asset stays in safe_zone does NOT trigger an alert."""
        engine = TheftEngine()
        cam = _camera()

        # Step 1: Associate (person near asset in safe_zone)
        for t in [1.0, 2.0, 3.0]:
            objects = [_person(x=100, y=100), _asset(x=120, y=120, current_zones=["safe_zone"])]
            engine.process(cam, objects, frame_time=t)

        # Step 2: Person walks to exit, BUT asset remains safely in safe_zone and was never carried!
        objects = [
            _person(x=800, y=800, current_zones=["exit_door"]),
            _asset(x=120, y=120, current_zones=["safe_zone"]),
        ]
        verdicts = engine.process(cam, objects, frame_time=5.0)

        # Should NOT trigger theft alert because asset was never carried and is still in home zone
        assert not verdicts
