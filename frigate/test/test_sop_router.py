"""Unit tests for SOP policy using the per-module folder layout."""

import os
import tempfile
import unittest
from pathlib import Path

import yaml

from frigate.behavior.sop_router import (
    SOPRouter,
    parse_enabled,
    set_sop_enabled_in_file,
)


def _write_sop(directory: str, module: str, payload: dict) -> None:
    module_dir = Path(directory) / module
    module_dir.mkdir(parents=True, exist_ok=True)
    path = module_dir / f"{payload['sop_id']}.yaml"
    with path.open("w", encoding="utf-8") as handle:
        yaml.dump(payload, handle, sort_keys=False)


class TestSOPRouter(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.sops_dir = self._tmpdir.name

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_ignores_root_level_yaml(self) -> None:
        root = Path(self.sops_dir) / "SOP-ROOT.yaml"
        with root.open("w", encoding="utf-8") as handle:
            yaml.dump(
                {
                    "sop_id": "SOP-ROOT",
                    "module_engine": "theft",
                    "enabled": True,
                    "actions": {"trigger_alert": True},
                },
                handle,
            )
        router = SOPRouter(self.sops_dir)
        self.assertNotIn("SOP-ROOT", router.rules)
        decision = router.evaluate("theft", "cam", "zone", labels=["laptop"])
        self.assertTrue(decision.should_publish)
        self.assertEqual(decision.reason, "no_sops")

    def test_theft_assets_from_module_folder(self) -> None:
        _write_sop(
            self.sops_dir,
            "theft",
            {
                "sop_id": "SOP-001",
                "title": "Protected Asset Theft Detection",
                "category": "theft",
                "enabled": True,
                "module_engine": "theft",
                "parameters": {
                    "assets": ["laptop", "backpack", "handbag", "suitcase"]
                },
                "actions": {"trigger_alert": True, "widen_bbox": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        matched = router.evaluate(
            "theft", "dahua_cam2", "loitering", labels=["person", "laptop"]
        )
        self.assertTrue(matched.should_publish)
        self.assertEqual(matched.matches[0]["sop_id"], "SOP-001")
        skipped = router.evaluate(
            "theft", "dahua_cam2", "loitering", labels=["person", "cell phone"]
        )
        self.assertFalse(skipped.should_publish)
        self.assertEqual(skipped.reason, "not_in_scope")

    def test_intrusion_objects_from_module_folder(self) -> None:
        _write_sop(
            self.sops_dir,
            "intrusion",
            {
                "sop_id": "SOP-269",
                "title": "Perimeter Intrusion Detection",
                "category": "intrusion",
                "enabled": True,
                "module_engine": "intrusion",
                "parameters": {"objects": ["person", "car", "truck"]},
                "actions": {"trigger_alert": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        decision = router.evaluate("intrusion", "cam", "fence", labels=["person"])
        self.assertTrue(decision.should_publish)
        self.assertEqual(decision.reason, "matched")

    def test_disabled_module_sops_suppress(self) -> None:
        _write_sop(
            self.sops_dir,
            "theft",
            {
                "sop_id": "SOP-001",
                "title": "Protected Asset Theft Detection",
                "enabled": False,
                "module_engine": "theft",
                "actions": {"trigger_alert": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        decision = router.evaluate("theft", "cam", "zone", labels=["laptop"])
        self.assertFalse(decision.should_publish)
        self.assertEqual(decision.reason, "all_disabled")

    def test_occupancy_max_limit(self) -> None:
        _write_sop(
            self.sops_dir,
            "occupancy",
            {
                "sop_id": "SOP-189",
                "title": "Maximum People in Room/Zone",
                "category": "occupancy",
                "enabled": True,
                "module_engine": "occupancy",
                "parameters": {"objects": ["person"], "max_limit": 5},
                "actions": {"trigger_alert": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        over = router.evaluate(
            "occupancy", "cam", "room", labels=["person"], occupancy_count=6
        )
        under = router.evaluate(
            "occupancy", "cam", "room", labels=["person"], occupancy_count=3
        )
        self.assertTrue(over.should_publish)
        self.assertFalse(under.should_publish)

    def test_access_control_unknown_identity(self) -> None:
        _write_sop(
            self.sops_dir,
            "access_control",
            {
                "sop_id": "SOP-002",
                "title": "Authorized Employees Only",
                "category": "access_control",
                "enabled": True,
                "module_engine": "face_recognition",
                "parameters": {
                    "objects": ["person"],
                    "identity_required": True,
                    "action_on_unknown": "alert",
                },
                "actions": {"trigger_alert": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        unknown = router.evaluate(
            "access_control",
            "cam",
            "stockroom",
            labels=["person"],
            identity="unknown",
        )
        known = router.evaluate(
            "access_control",
            "cam",
            "stockroom",
            labels=["person"],
            identity="staff-01",
        )
        self.assertTrue(unknown.should_publish)
        self.assertFalse(known.should_publish)

    def test_lpr_trigger_alert_false_suppresses(self) -> None:
        _write_sop(
            self.sops_dir,
            "lpr",
            {
                "sop_id": "SOP-265",
                "title": "License Plate Capture",
                "enabled": True,
                "module_engine": "lpr",
                "parameters": {"objects": ["car", "truck"]},
                "actions": {"trigger_alert": False},
            },
        )
        router = SOPRouter(self.sops_dir)
        decision = router.evaluate("lpr", "gate", "gate_in", labels=["car"])
        self.assertFalse(decision.should_publish)
        self.assertEqual(decision.reason, "trigger_alert_false")

    def test_toggle_file_then_reload(self) -> None:
        _write_sop(
            self.sops_dir,
            "intrusion",
            {
                "sop_id": "SOP-269",
                "title": "Perimeter Intrusion Detection",
                "enabled": True,
                "module_engine": "intrusion",
                "actions": {"trigger_alert": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        self.assertTrue(
            router.evaluate("intrusion", "cam", "zone", labels=["person"]).should_publish
        )
        path = os.path.join(self.sops_dir, "intrusion", "SOP-269.yaml")
        with open(path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
        data["enabled"] = False
        with open(path, "w", encoding="utf-8") as handle:
            yaml.dump(data, handle)
        router.reload_sops()
        decision = router.evaluate("intrusion", "cam", "zone", labels=["person"])
        self.assertFalse(decision.should_publish)
        self.assertEqual(decision.reason, "all_disabled")

    def test_parse_enabled_quoted_false(self) -> None:
        self.assertFalse(parse_enabled("false"))
        self.assertFalse(parse_enabled("False"))
        self.assertFalse(parse_enabled("no"))
        self.assertFalse(parse_enabled(0))
        self.assertTrue(parse_enabled("true"))
        self.assertTrue(parse_enabled(True))

    def test_loitering_module_gates_cards(self) -> None:
        _write_sop(
            self.sops_dir,
            "loitering",
            {
                "sop_id": "SOP-120",
                "title": "Unauthorized Loitering / Dwell",
                "category": "loitering",
                "enabled": True,
                "module_engine": "loitering",
                "parameters": {"objects": ["person"]},
                "actions": {"trigger_alert": True},
            },
        )
        router = SOPRouter(self.sops_dir)
        matched = router.evaluate(
            "loitering", "cam", "yard", labels=["person"]
        )
        skipped = router.evaluate(
            "loitering", "cam", "yard", labels=["car"]
        )
        self.assertTrue(matched.should_publish)
        self.assertEqual(matched.matches[0]["sop_id"], "SOP-120")
        self.assertFalse(skipped.should_publish)
        self.assertEqual(skipped.reason, "not_in_scope")

    def test_set_sop_enabled_in_file_preserves_yaml(self) -> None:
        module_dir = Path(self.sops_dir) / "loitering"
        module_dir.mkdir(parents=True, exist_ok=True)
        path = module_dir / "SOP-120.yaml"
        path.write_text(
            (
                "sop_id: SOP-120\n"
                "title: Unauthorized Loitering / Dwell\n"
                "enabled: true\n"
                "module_engine: loitering\n"
                "parameters:\n"
                "  objects:\n"
                "    - person\n"
                "actions:\n"
                "  trigger_alert: true\n"
            ),
            encoding="utf-8",
        )
        updated = set_sop_enabled_in_file(str(path), False)
        text = path.read_text(encoding="utf-8")
        self.assertFalse(updated["enabled"])
        self.assertIn("enabled: false", text)
        self.assertIn("title: Unauthorized Loitering / Dwell", text)
        self.assertIn("trigger_alert: true", text)
        self.assertNotIn("enabled: true", text)

        router = SOPRouter(self.sops_dir)
        self.assertFalse(
            router.evaluate(
                "loitering", "cam", "yard", labels=["person"]
            ).should_publish
        )
        set_sop_enabled_in_file(str(path), True)
        router._last_check = 0.0
        decision = router.evaluate("loitering", "cam", "yard", labels=["person"])
        self.assertTrue(decision.should_publish)

    def test_quoted_enabled_false_is_disabled(self) -> None:
        module_dir = Path(self.sops_dir) / "theft"
        module_dir.mkdir(parents=True, exist_ok=True)
        path = module_dir / "SOP-001.yaml"
        path.write_text(
            (
                'sop_id: "SOP-001"\n'
                'title: "Protected Asset Theft Detection"\n'
                'enabled: "false"\n'
                'module_engine: "theft"\n'
                "actions:\n"
                "  trigger_alert: true\n"
            ),
            encoding="utf-8",
        )
        router = SOPRouter(self.sops_dir)
        self.assertFalse(router.rules["SOP-001"].enabled)
        decision = router.evaluate("theft", "cam", "zone", labels=["laptop"])
        self.assertFalse(decision.should_publish)
        self.assertEqual(decision.reason, "all_disabled")

    def test_real_catalog_includes_loitering_module(self) -> None:
        catalog = os.path.abspath(os.path.join("config", "sops"))
        loitering = os.path.join(catalog, "loitering")
        if not os.path.isdir(loitering):
            self.skipTest("config/sops/loitering is not present")
        router = SOPRouter(catalog)
        self.assertIn("SOP-120", router.rules)
        self.assertEqual(router.rules["SOP-120"].module, "loitering")
        for module in (
            "intrusion",
            "loitering",
            "occupancy",
            "access_control",
            "lpr",
            "theft",
            "abandoned",
        ):
            self.assertTrue(
                os.path.isdir(os.path.join(catalog, module)),
                f"missing SOP module folder {module}",
            )


if __name__ == "__main__":
    unittest.main()
