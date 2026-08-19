"""SOP Router: policy gate and dispatcher for enterprise SOP rules.

Recommended pipeline (do not replace zone engines with SOP YAML):

    Camera frames
      → YOLO detector + tracker
      → Zone engines (intrusion / loitering / abandoned / theft)
      → SOP Router  ← this module
            match enabled rules by engine + camera + zone + object
            suppress if product is disabled or trigger_alert is false
            enrich review metadata (sop_id, title, badge, widen_bbox)
            optional webhook
      → ReviewSegmentMaintainer publishes the card
      → UI tabs + Settings catalog

Zone polygons, dwell, carry, and association stay in camera zone config.
SOPs are operational procedures on top of those verdicts.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional

import yaml

logger = logging.getLogger(__name__)

DEFAULT_SOPS_DIR = "/config/sops"
WEBHOOK_COOLDOWN_SECONDS = 60.0
RELOAD_CHECK_SECONDS = 1.0


def resolve_sops_dir(preferred: str | None = None) -> str:
    """Resolve the SOP YAML directory inside Docker or a local checkout."""
    candidates = []
    if preferred:
        candidates.append(preferred)
    candidates.append(DEFAULT_SOPS_DIR)
    candidates.append(os.path.abspath(os.path.join("config", "sops")))
    for path in candidates:
        if os.path.isdir(path):
            return path
    return candidates[0]


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        if "," in value:
            return [p.strip() for p in value.split(",") if p.strip()]
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [str(x).strip() for x in value if str(x).strip()]
    return []


def _module_from_path(sops_dir: str, filepath: str) -> str:
    """Return the module folder name (theft, intrusion, ...) or '' for root files."""
    try:
        rel = os.path.relpath(filepath, sops_dir)
    except ValueError:
        return ""
    parts = rel.replace("\\", "/").split("/")
    if len(parts) < 2:
        return ""
    return parts[0].strip()


def _label_filters(params: dict[str, Any]) -> list[str]:
    """Union of label lists used by the existing per-module SOP YAML files."""
    labels: list[str] = []
    for key in ("objects", "assets", "bag_objects"):
        labels.extend(_as_list(params.get(key)))
    return labels


def parse_enabled(value: Any, default: bool = True) -> bool:
    """Parse YAML enabled flags, including quoted 'false' / 'no' / 0."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    text = str(value).strip().lower()
    if text in ("true", "yes", "on", "1"):
        return True
    if text in ("false", "no", "off", "0"):
        return False
    return default


# Top-level `enabled:` only — do not rewrite nested keys or comments.
_ENABLED_LINE = re.compile(r"^enabled:[ \t]*.*$", re.IGNORECASE | re.MULTILINE)


def set_sop_enabled_in_file(filepath: str, enabled: bool) -> dict[str, Any]:
    """Flip the top-level enabled: line in-place so the rest of the SOP YAML is unchanged."""
    with open(filepath, "r", encoding="utf-8") as handle:
        original = handle.read()
    newline = "\r\n" if "\r\n" in original else "\n"
    value = "true" if enabled else "false"
    if _ENABLED_LINE.search(original):
        updated = _ENABLED_LINE.sub(f"enabled: {value}", original, count=1)
    else:
        body = original if original.endswith(("\n", "\r\n")) else original + newline
        updated = f"{body}enabled: {value}{newline}"

    directory = os.path.dirname(os.path.abspath(filepath)) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".sop-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, filepath)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    with open(filepath, "r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle)
    if not isinstance(loaded, dict):
        raise ValueError(f"SOP file {filepath} is not a YAML mapping after update.")
    if parse_enabled(loaded.get("enabled"), not enabled) != enabled:
        raise ValueError(
            f"SOP file {filepath} did not persist enabled={enabled}."
        )
    loaded["enabled"] = enabled
    return loaded


@dataclass
class SOPAction:
    trigger_alert: bool = True
    ui_badge_color: str = "#EF4444"
    widen_bbox: bool = False
    webhook: Optional[str] = None


@dataclass
class SOPRule:
    sop_id: str
    title: str
    category: str
    severity: str
    enabled: bool
    module_engine: str
    module: str = ""
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    actions: SOPAction = field(default_factory=SOPAction)
    filepath: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "sop_id": self.sop_id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "severity": self.severity,
            "enabled": self.enabled,
            "module": self.module or self.category,
            "module_engine": self.module_engine,
            "parameters": dict(self.parameters),
            "actions": {
                "trigger_alert": self.actions.trigger_alert,
                "ui_badge_color": self.actions.ui_badge_color,
                "widen_bbox": self.actions.widen_bbox,
                "webhook": self.actions.webhook,
            },
            "filepath": self.filepath,
        }

    def match_payload(
        self, camera: str, zone: str
    ) -> dict[str, Any]:
        return {
            "sop_id": self.sop_id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "severity": self.severity,
            "camera": camera,
            "zone": zone,
            "module": self.module or self.category,
            "module_engine": self.module_engine,
            "actions": {
                "trigger_alert": self.actions.trigger_alert,
                "ui_badge_color": self.actions.ui_badge_color,
                "widen_bbox": self.actions.widen_bbox,
                "webhook": self.actions.webhook,
            },
        }


@dataclass
class SOPDecision:
    """Result of applying SOP policy to one engine verdict."""

    should_publish: bool
    matches: list[dict[str, Any]] = field(default_factory=list)
    suppressed: bool = False
    reason: str = "no_sops"

    def apply_to_metadata(self, metadata: dict[str, Any] | None) -> dict[str, Any]:
        meta = dict(metadata or {})
        if not self.matches:
            return meta
        primary = self.matches[0]
        actions = primary.get("actions") or {}
        meta["sop_id"] = primary.get("sop_id")
        meta["sop_title"] = primary.get("title")
        meta["sop_category"] = primary.get("category")
        meta["sop_severity"] = primary.get("severity")
        meta["ui_badge_color"] = actions.get("ui_badge_color")
        meta["widen_bbox"] = any(
            bool((m.get("actions") or {}).get("widen_bbox")) for m in self.matches
        )
        meta["sops"] = [
            {
                "sop_id": m.get("sop_id"),
                "title": m.get("title"),
                "severity": m.get("severity"),
                "category": m.get("category"),
            }
            for m in self.matches
        ]
        if primary.get("title"):
            meta["title"] = primary["title"]
        return meta


class SOPRouter:
    """Loads SOP YAML files and decides whether an engine verdict may publish."""

    def __init__(self, sops_dir: str | None = None) -> None:
        self.sops_dir = resolve_sops_dir(sops_dir)
        self.rules: dict[str, SOPRule] = {}
        self._lock = threading.Lock()
        self._signature: tuple[Any, ...] = ()
        self._last_check = 0.0
        self._last_webhook: dict[str, float] = {}
        self.reload_sops()

    def reload_sops(self) -> int:
        """Scan sops_dir for all .yaml / .yml SOP definitions, including disabled."""
        loaded: dict[str, SOPRule] = {}
        if not os.path.isdir(self.sops_dir):
            logger.warning("SOP directory %s does not exist.", self.sops_dir)
            with self._lock:
                self.rules = {}
                self._signature = self._dir_signature()
            return 0

        pattern = os.path.join(self.sops_dir, "**", "*.yaml")
        alt_pattern = os.path.join(self.sops_dir, "**", "*.yml")
        filepaths = glob.glob(pattern, recursive=True) + glob.glob(
            alt_pattern, recursive=True
        )

        for filepath in filepaths:
            module = _module_from_path(self.sops_dir, filepath)
            if not module:
                # Only load config/sops/<module>/*.yaml — skip loose root files.
                continue
            try:
                with open(filepath, "r", encoding="utf-8") as handle:
                    data = yaml.safe_load(handle)
                if not data or not isinstance(data, dict):
                    continue
                sop_id = data.get("sop_id")
                if not sop_id:
                    continue
                actions_data = data.get("actions") or {}
                actions = SOPAction(
                    trigger_alert=parse_enabled(
                        actions_data.get("trigger_alert"), True
                    ),
                    ui_badge_color=str(
                        actions_data.get("ui_badge_color", "#EF4444")
                    ),
                    widen_bbox=parse_enabled(
                        actions_data.get("widen_bbox"), False
                    ),
                    webhook=actions_data.get("webhook"),
                )
                loaded[str(sop_id)] = SOPRule(
                    sop_id=str(sop_id),
                    title=str(data.get("title", sop_id)),
                    description=str(data.get("description") or ""),
                    category=str(data.get("category") or module),
                    module=module,
                    severity=str(data.get("severity", "info")),
                    enabled=parse_enabled(data.get("enabled"), True),
                    module_engine=str(data.get("module_engine") or module),
                    parameters=data.get("parameters") or {},
                    actions=actions,
                    filepath=filepath,
                )
            except Exception as exc:
                logger.error("Error loading SOP file %s: %s", filepath, exc)

        with self._lock:
            self.rules = loaded
            self._signature = self._dir_signature()

        logger.info(
            "Loaded %s SOP rules (%s enabled) from %s.",
            len(loaded),
            sum(1 for rule in loaded.values() if rule.enabled),
            self.sops_dir,
        )
        return len(loaded)

    def maybe_reload(self) -> None:
        now = time.monotonic()
        if now - self._last_check < RELOAD_CHECK_SECONDS:
            return
        self._last_check = now
        if self._dir_signature() != self._signature:
            self.reload_sops()

    def evaluate(
        self,
        module_engine: str,
        camera: str,
        zone: str = "",
        object_label: str | None = None,
        tracked_object: dict[str, Any] | None = None,
        labels: list[str] | None = None,
        identity: str | None = None,
        occupancy_count: int | None = None,
    ) -> SOPDecision:
        """Apply SOP policy for one module folder (theft, intrusion, ...).

        Lookup is by module folder / category, not only module_engine, because
        access_control YAML uses module_engine: face_recognition.
        """
        self.maybe_reload()
        found_labels: list[str] = []
        for item in labels or []:
            if item and item not in found_labels:
                found_labels.append(item)
        if object_label and object_label not in found_labels:
            found_labels.append(object_label)
        if tracked_object:
            tracked_label = tracked_object.get("label")
            if tracked_label and tracked_label not in found_labels:
                found_labels.append(str(tracked_label))

        with self._lock:
            engine_rules = self._rules_for_module(module_engine)
            enabled_rules = [rule for rule in engine_rules if rule.enabled]

        if not engine_rules:
            return SOPDecision(should_publish=True, reason="no_sops")

        if not enabled_rules:
            return SOPDecision(
                should_publish=False,
                suppressed=True,
                reason="all_disabled",
            )

        matches: list[SOPRule] = []
        for rule in enabled_rules:
            if self._rule_matches(
                rule,
                camera,
                zone,
                found_labels,
                identity=identity,
                occupancy_count=occupancy_count,
            ):
                matches.append(rule)

        alert_matches = [rule for rule in matches if rule.actions.trigger_alert]
        suppress_matches = [
            rule for rule in matches if not rule.actions.trigger_alert
        ]

        if alert_matches:
            return SOPDecision(
                should_publish=True,
                matches=[rule.match_payload(camera, zone) for rule in alert_matches],
                reason="matched",
            )
        if suppress_matches:
            return SOPDecision(
                should_publish=False,
                matches=[
                    rule.match_payload(camera, zone) for rule in suppress_matches
                ],
                suppressed=True,
                reason="trigger_alert_false",
            )
        return SOPDecision(
            should_publish=False,
            suppressed=True,
            reason="not_in_scope",
        )

    def _rules_for_module(self, module: str) -> list[SOPRule]:
        key = (module or "").strip().lower()
        if not key:
            return []
        found: list[SOPRule] = []
        for rule in self.rules.values():
            if (
                (rule.module or "").lower() == key
                or (rule.category or "").lower() == key
                or (rule.module_engine or "").lower() == key
            ):
                found.append(rule)
        return found

    def get_effective_parameters(
        self,
        module: str,
        camera: str = "",
        zone: str = "",
    ) -> dict[str, Any]:
        """Merge parameters from enabled SOP rules for a behavior module.

        Zone / camera config remains the base; callers overlay these values so
        SOP YAML thresholds (dwell, inertia, bag lists, etc.) drive runtime.
        Later matching rules override earlier keys.
        """
        self.maybe_reload()
        merged: dict[str, Any] = {}
        with self._lock:
            rules = list(self._rules_for_module(module))

        for rule in rules:
            if not rule.enabled:
                continue
            params = dict(rule.parameters or {})
            cams = _as_list(params.get("cameras") or params.get("camera"))
            zones = _as_list(params.get("zones") or params.get("zone"))
            if cams and camera and camera not in cams:
                continue
            if zones and zone and zone not in zones:
                continue
            for key, value in params.items():
                if key in ("cameras", "camera", "zones", "zone") or value is None:
                    continue
                merged[key] = value
        # Prefer latest inertia_frames alias used by intrusion SOP YAML
        if "inertia_frames" in merged and merged.get("inertia_frames") is not None:
            merged["inertia"] = merged["inertia_frames"]
        return merged

    def route_module_event(
        self,
        module_engine: str,
        camera: str,
        zone: str,
        tracked_object: Optional[dict[str, Any]] = None,
        verdict: Optional[Any] = None,
    ) -> list[dict[str, Any]]:
        """Back-compat wrapper used by older call sites."""
        del verdict
        decision = self.evaluate(
            module_engine,
            camera,
            zone,
            tracked_object=tracked_object,
        )
        if not decision.should_publish:
            return []
        return decision.matches

    def fire_webhooks(
        self,
        decision: SOPDecision,
        *,
        camera: str,
        zone: str,
        review_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not decision.matches:
            return
        now = time.time()
        for match in decision.matches:
            webhook = (match.get("actions") or {}).get("webhook")
            if not webhook:
                continue
            sop_id = match.get("sop_id") or ""
            key = f"{sop_id}|{camera}|{zone}"
            last = self._last_webhook.get(key)
            if last is not None and (now - last) < WEBHOOK_COOLDOWN_SECONDS:
                continue
            self._last_webhook[key] = now
            payload = {
                "sop_id": sop_id,
                "title": match.get("title"),
                "category": match.get("category"),
                "severity": match.get("severity"),
                "camera": camera,
                "zone": zone,
                "module_engine": match.get("module_engine"),
                "review_id": review_id,
                "metadata": metadata or {},
            }
            thread = threading.Thread(
                target=_post_webhook,
                args=(webhook, payload),
                name=f"sop-webhook-{sop_id}",
                daemon=True,
            )
            thread.start()

    def _rule_matches(
        self,
        rule: SOPRule,
        camera: str,
        zone: str,
        labels: list[str],
        *,
        identity: str | None = None,
        occupancy_count: int | None = None,
    ) -> bool:
        params = rule.parameters or {}
        cameras = _as_list(params.get("cameras"))
        if cameras and camera not in cameras:
            return False

        zone_filters = _as_list(params.get("zones"))
        zone_filters += _as_list(params.get("gate_in_zones"))
        zone_filters += _as_list(params.get("gate_out_zones"))
        if zone_filters and zone and zone not in zone_filters:
            return False

        wanted = _label_filters(params)
        if wanted:
            if not labels:
                return False
            wanted_l = {item.lower() for item in wanted}
            if not any(str(item).lower() in wanted_l for item in labels):
                return False

        module = (rule.module or rule.category or "").lower()

        if module == "occupancy" or rule.module_engine == "occupancy":
            if occupancy_count is None:
                return False
            max_limit = params.get("max_limit")
            min_limit = params.get("min_limit")
            over_max = max_limit is not None and occupancy_count > int(max_limit)
            under_min = (
                min_limit is not None
                and occupancy_count > 0
                and occupancy_count < int(min_limit)
            )
            if not (over_max or under_min):
                return False

        if module == "access_control" or params.get("identity_required"):
            authorized = [
                item.lower()
                for item in (
                    _as_list(params.get("authorized_roles"))
                    + _as_list(params.get("authorized_identities"))
                    + _as_list(params.get("allow_identities"))
                )
            ]
            ident = (identity or "unknown").strip().lower() or "unknown"
            if ident in authorized:
                return False
            if params.get("identity_required") or params.get("action_on_unknown"):
                if ident not in ("unknown", "", "none") and not authorized:
                    # Recognized identity and no allow-list → not an access violation.
                    return False

        return True

    def _dir_signature(self) -> tuple[Any, ...]:
        if not os.path.isdir(self.sops_dir):
            return (self.sops_dir, None)
        entries: list[tuple[str, float]] = []
        try:
            for root, _dirs, files in os.walk(self.sops_dir):
                for name in files:
                    if not name.endswith((".yaml", ".yml")):
                        continue
                    path = os.path.join(root, name)
                    try:
                        stat = os.stat(path)
                        entries.append((path, stat.st_mtime, stat.st_size))
                    except OSError:
                        continue
        except OSError:
            return (self.sops_dir, None)
        entries.sort()
        return (self.sops_dir, tuple(entries))


def _post_webhook(url: str, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            response.read()
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        logger.warning("SOP webhook failed for %s: %s", url, exc)


_router: SOPRouter | None = None
_router_lock = threading.Lock()


def get_sop_router() -> SOPRouter:
    global _router
    with _router_lock:
        if _router is None:
            _router = SOPRouter()
        return _router


def reset_sop_router_for_tests() -> None:
    global _router
    with _router_lock:
        _router = None
