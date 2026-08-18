"""Unit tests for the abandoned baggage (AOD) engine."""

import unittest
from types import SimpleNamespace

from frigate.behavior.abandoned.engine import AbandonedEngine


def _camera(abandoned_kwargs=None):
    abandoned = SimpleNamespace(
        enabled=True,
        bag_objects=["suitcase", "handbag", "backpack"],
        person_objects=["person"],
        distance_threshold=100,
        unattended_time=5.0,
        cooldown_seconds=120,
        min_bag_score=0.5,
        carry_iou=0.12,
    )
    if abandoned_kwargs:
        for k, v in abandoned_kwargs.items():
            setattr(abandoned, k, v)

    zone = SimpleNamespace(abandoned=abandoned)
    detect = SimpleNamespace(width=1920, height=1080)
    return SimpleNamespace(
        name="cam1",
        zones={"lobby": zone},
        detect=detect,
    )


def _bag(**overrides):
    base = {
        "id": "bag1",
        "label": "suitcase",
        "score": 0.9,
        "frame_time": 1000.0,
        "box": [100, 100, 180, 220],
        "false_positive": False,
    }
    base.update(overrides)
    return base


def _person(box=None, pid="p1"):
    return {
        "id": pid,
        "label": "person",
        "score": 0.9,
        "frame_time": 1000.0,
        "box": box or [90, 40, 200, 280],
        "false_positive": False,
    }


class TestAbandonedEngine(unittest.TestCase):
    def test_carried_bag_rejected(self):
        engine = AbandonedEngine()
        # Person box almost fully overlaps bag → carried
        verdict = engine.evaluate(
            _bag(),
            [_person(box=[80, 50, 220, 300])],
            _camera(),
            "lobby",
            now=1000.0,
        )
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.status, "carried")
        self.assertIn("carried", verdict.reason_codes)

    def test_attended_nearby_person(self):
        engine = AbandonedEngine()
        # Person feet near bag center, not overlapping enough to be carried
        bag = _bag(box=[400, 400, 480, 520])
        person = _person(box=[420, 200, 500, 450])  # feet at y=450 near bag
        verdict = engine.evaluate(bag, [person], _camera(), "lobby", now=1000.0)
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.status, "attended")

    def test_abandoned_after_dwell(self):
        engine = AbandonedEngine()
        bag = _bag(box=[400, 400, 480, 520])
        cam = _camera()
        # No persons nearby
        first = engine.evaluate(bag, [], cam, "lobby", now=1000.0)
        self.assertFalse(first.accepted)
        self.assertEqual(first.status, "unattended")

        second = engine.evaluate(
            {**bag, "frame_time": 1006.0},
            [],
            cam,
            "lobby",
            now=1006.0,
        )
        self.assertTrue(second.accepted)
        self.assertEqual(second.status, "abandoned")
        self.assertIn("unattended_timeout", second.reason_codes)

    def test_cooldown_blocks_repeat(self):
        engine = AbandonedEngine()
        bag = _bag(box=[400, 400, 480, 520])
        cam = _camera()
        engine.evaluate(bag, [], cam, "lobby", now=1000.0)
        accepted = engine.evaluate(
            {**bag, "frame_time": 1006.0}, [], cam, "lobby", now=1006.0
        )
        self.assertTrue(accepted.accepted)
        engine.mark_alerted("cam1", "lobby", "bag1", 1006.0)

        blocked = engine.evaluate(
            {**bag, "frame_time": 1010.0}, [], cam, "lobby", now=1010.0
        )
        self.assertFalse(blocked.accepted)
        self.assertIn("cooldown", blocked.reason_codes)

    def test_low_confidence_rejected(self):
        engine = AbandonedEngine()
        verdict = engine.evaluate(
            _bag(score=0.2),
            [],
            _camera(),
            "lobby",
            now=1000.0,
        )
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.reason_codes, ["low_confidence"])


if __name__ == "__main__":
    unittest.main()
