"""Record events for object, audio, etc. detections."""

import logging
import queue
import threading
from multiprocessing import Queue
from multiprocessing.synchronize import Event as MpEvent
from typing import Any

from frigate.config import FrigateConfig
from frigate.events.maintainer import EventStateEnum, EventTypeEnum
from frigate.models import Timeline
from frigate.util.builtin import to_relative_box

logger = logging.getLogger(__name__)


class TimelineProcessor(threading.Thread):
    """Handle timeline queue and update DB."""

    def __init__(
        self,
        config: FrigateConfig,
        queue: Queue,
        stop_event: MpEvent,
    ) -> None:
        super().__init__(name="timeline_processor")
        self.config = config
        self.queue = queue
        self.stop_event = stop_event
        self.pre_event_cache: dict[str, list[dict[str, Any]]] = {}

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                (
                    camera,
                    input_type,
                    event_type,
                    prev_event_data,
                    event_data,
                ) = self.queue.get(timeout=1)
            except queue.Empty:
                continue

            if input_type == EventTypeEnum.tracked_object:
                # None prev_event_data is only allowed for the start of an event
                if event_type != EventStateEnum.start and prev_event_data is None:
                    continue

                self.handle_object_detection(
                    camera, event_type, prev_event_data, event_data
                )
            elif input_type == EventTypeEnum.api:
                self.handle_api_entry(camera, event_type, event_data)

    def insert_or_save(
        self,
        entry: dict[str, Any],
        prev_event_data: dict[Any, Any],
        event_data: dict[Any, Any],
    ) -> None:
        """Insert into db or cache."""
        id = entry[Timeline.source_id]
        if not event_data["has_clip"] and not event_data["has_snapshot"]:
            # the related event has not been saved yet, should be added to cache
            if id in self.pre_event_cache.keys():
                self.pre_event_cache[id].append(entry)
            else:
                self.pre_event_cache[id] = [entry]
        else:
            # the event is saved, insert to db and insert cached into db
            if id in self.pre_event_cache.keys():
                for e in self.pre_event_cache[id]:
                    Timeline.insert(e).execute()

                self.pre_event_cache.pop(id)

            Timeline.insert(entry).execute()

    def handle_object_detection(
        self,
        camera: str,
        event_type: str,
        prev_event_data: dict[Any, Any],
        event_data: dict[Any, Any],
    ) -> bool:
        """Handle object detection."""
        save = False
        camera_config = self.config.cameras[camera]
        event_id = event_data["id"]

        timeline_entry = {
            Timeline.timestamp: event_data["frame_time"],
            Timeline.camera: camera,
            Timeline.source: "tracked_object",
            Timeline.source_id: event_id,
            Timeline.data: {
                "box": to_relative_box(
                    camera_config.detect.width,
                    camera_config.detect.height,
                    event_data["box"],
                ),
                "label": event_data["label"],
                "sub_label": event_data.get("sub_label"),
                "region": to_relative_box(
                    camera_config.detect.width,
                    camera_config.detect.height,
                    event_data["region"],
                ),
                "attribute": "",
                "score": event_data["score"],
            },
        }

        # update sub labels for existing entries that haven't been added yet
        if (
            prev_event_data != None
            and prev_event_data["sub_label"] != event_data["sub_label"]
            and event_id in self.pre_event_cache.keys()
        ):
            for e in self.pre_event_cache[event_id]:
                e[Timeline.data]["sub_label"] = event_data["sub_label"]

        if event_type == EventStateEnum.start:
            timeline_entry[Timeline.class_type] = "visible"
            save = True
            self.insert_or_save(timeline_entry, prev_event_data, event_data)
            return True

        if event_type == EventStateEnum.end:
            # Close loitering stories cleanly: if dwell was confirmed and the
            # track ends, emit left_zone so event details always get step 3.
            confirmed = sorted(
                set((prev_event_data or {}).get("zone_loitering_confirmed") or [])
                | set(event_data.get("zone_loitering_confirmed") or [])
            )
            if confirmed:
                left_entry = {
                    Timeline.timestamp: event_data["frame_time"],
                    Timeline.camera: timeline_entry[Timeline.camera],
                    Timeline.source: timeline_entry[Timeline.source],
                    Timeline.source_id: timeline_entry[Timeline.source_id],
                    Timeline.class_type: "left_zone",
                    Timeline.data: {
                        **timeline_entry[Timeline.data],
                        "zones": confirmed,
                    },
                }
                self.insert_or_save(left_entry, prev_event_data, event_data)

            # Close intrusion stories: if still latched when track ends, emit left.
            latched = sorted(
                set((prev_event_data or {}).get("zone_intrusion_latched") or [])
                | set(event_data.get("zone_intrusion_latched") or [])
            )
            if latched:
                left_intr = {
                    Timeline.timestamp: event_data["frame_time"],
                    Timeline.camera: timeline_entry[Timeline.camera],
                    Timeline.source: timeline_entry[Timeline.source],
                    Timeline.source_id: timeline_entry[Timeline.source_id],
                    Timeline.class_type: "left_zone",
                    Timeline.data: {
                        **timeline_entry[Timeline.data],
                        "zones": latched,
                    },
                }
                self.insert_or_save(left_intr, prev_event_data, event_data)

            timeline_entry[Timeline.class_type] = "gone"
            self.insert_or_save(timeline_entry, prev_event_data, event_data)
            return True

        if event_type != EventStateEnum.update:
            return False

        # Industrial loitering lifecycle may emit multiple rows per update:
        # detected → entered zone → loitering confirmed → left zone.
        entries: list[dict[str, Any]] = []

        def _clone(class_type: str, zones: list[str] | None = None) -> dict[str, Any]:
            entry = {
                Timeline.timestamp: timeline_entry[Timeline.timestamp],
                Timeline.camera: timeline_entry[Timeline.camera],
                Timeline.source: timeline_entry[Timeline.source],
                Timeline.source_id: timeline_entry[Timeline.source_id],
                Timeline.class_type: class_type,
                Timeline.data: dict(timeline_entry[Timeline.data]),
            }
            if zones is not None:
                entry[Timeline.data]["zones"] = zones
            return entry

        prev_pending = set(prev_event_data.get("zone_loitering_active") or [])
        curr_pending = set(event_data.get("zone_loitering_active") or [])
        new_pending = sorted(curr_pending - prev_pending)
        if new_pending:
            # Physical presence in a loitering zone (dwell clock started)
            entries.append(_clone("entered_zone", new_pending))

        prev_confirmed = set(prev_event_data.get("zone_loitering_confirmed") or [])
        curr_confirmed = set(event_data.get("zone_loitering_confirmed") or [])
        newly_confirmed = sorted(curr_confirmed - prev_confirmed)
        if newly_confirmed:
            entries.append(_clone("loitering", newly_confirmed))

        prev_abandoned = set(prev_event_data.get("zone_abandoned_confirmed") or [])
        curr_abandoned = set(event_data.get("zone_abandoned_confirmed") or [])
        newly_abandoned = sorted(curr_abandoned - prev_abandoned)
        if newly_abandoned:
            entries.append(_clone("abandoned", newly_abandoned))

        # Intrusion lifecycle (sticky per person ID): intrusion (instant) → left.
        # No separate "entered_zone" row — alert fires immediately as intrusion.
        # Driven by latch, not current_zones flicker, so rows never spam.
        prev_intrusion = set(prev_event_data.get("zone_intrusion_latched") or [])
        curr_intrusion = set(event_data.get("zone_intrusion_latched") or [])
        new_intrusion = sorted(curr_intrusion - prev_intrusion)
        left_intrusion = sorted(prev_intrusion - curr_intrusion)
        if new_intrusion:
            entries.append(_clone("intrusion", new_intrusion))
        if left_intrusion:
            entries.append(_clone("left_zone", left_intrusion))

        prev_zones = set(prev_event_data.get("current_zones") or [])
        curr_zones = set(event_data.get("current_zones") or [])
        added_zones = sorted(curr_zones - prev_zones)
        left_zones = sorted(prev_zones - curr_zones)

        def _is_loiter_zone(z: str) -> bool:
            return z in camera_config.zones and getattr(
                camera_config.zones[z].loitering, "enabled", False
            )

        def _is_intrusion_zone(z: str) -> bool:
            return z in camera_config.zones and getattr(
                camera_config.zones[z].intrusion, "enabled", False
            )

        # Classic zone entry for remaining non-loitering / non-intrusion zones.
        # Intrusion and loitering zones are already covered above.
        other_added = [
            z
            for z in added_zones
            if z not in new_pending
            and z not in newly_confirmed
            and z not in new_intrusion
            and not _is_loiter_zone(z)
            and not _is_intrusion_zone(z)
        ]
        if other_added and not event_data.get("stationary"):
            entries.append(_clone("entered_zone", other_added))

        # Emit left_zone only when confirmed loitering ends (after grace), or
        # when leaving a non-managed zone. Intrusion left is latch-driven above.
        left_confirmed = sorted(prev_confirmed - curr_confirmed)
        other_left = [
            z
            for z in left_zones
            if not _is_loiter_zone(z)
            and not _is_intrusion_zone(z)
            and z not in left_intrusion
        ]
        left_for_timeline = sorted(set(left_confirmed) | set(other_left))
        if left_for_timeline:
            entries.append(_clone("left_zone", left_for_timeline))

        if not entries:
            if prev_event_data["stationary"] != event_data["stationary"]:
                entries.append(
                    _clone(
                        "stationary" if event_data["stationary"] else "active"
                    )
                )
            elif prev_event_data["attributes"] == {} and event_data["attributes"] != {}:
                attr_entry = _clone("attribute")
                attr_entry[Timeline.data]["attribute"] = list(
                    event_data["attributes"].keys()
                )[0]
                if len(event_data["current_attributes"]) > 0:
                    attr_entry[Timeline.data]["attribute_box"] = to_relative_box(
                        camera_config.detect.width,
                        camera_config.detect.height,
                        event_data["current_attributes"][0]["box"],
                    )
                entries.append(attr_entry)

        for entry in entries:
            self.insert_or_save(entry, prev_event_data, event_data)
            save = True

        return save

    def handle_api_entry(
        self,
        camera: str,
        event_type: str,
        event_data: dict[Any, Any],
    ) -> bool:
        if event_type != "start":
            return False

        if event_data.get("type", "api") == "audio":
            timeline_entry = {
                Timeline.class_type: "heard",
                Timeline.timestamp: event_data["start_time"],
                Timeline.camera: camera,
                Timeline.source: "audio",
                Timeline.source_id: event_data["id"],
                Timeline.data: {
                    "label": event_data["label"],
                    "sub_label": event_data.get("sub_label"),
                },
            }
        else:
            timeline_entry = {
                Timeline.class_type: "external",
                Timeline.timestamp: event_data["start_time"],
                Timeline.camera: camera,
                Timeline.source: "api",
                Timeline.source_id: event_data["id"],
                Timeline.data: {
                    "label": event_data["label"],
                    "sub_label": event_data.get("sub_label"),
                },
            }

        Timeline.insert(timeline_entry).execute()
        return True
