#!/usr/bin/env python3
"""
Mock MQTT event publisher to test the Loitering Detection pipeline.
Simulates a person entering the zone, dwelling for 12 seconds (tripping the alert),
and then exiting the zone.
"""

import json
import time
import paho.mqtt.client as mqtt

MQTT_HOST = "localhost"
MQTT_PORT = 1884
EVENT_TOPIC = "frigate/events"

def publish_event(client, event_type, event_id, x_min, y_min, x_max, y_max):
    payload = {
        "type": event_type,
        "before": {
            "id": event_id,
            "camera": "camera3",
            "label": "person",
            "current_zones": [],
            "box": [x_min, y_min, x_max, y_max],
            "area": (x_max - x_min) * (y_max - y_min),
            "region": [x_min - 20, y_min - 20, x_max + 20, y_max + 20],
            "frame_time": time.time()
        },
        "after": {
            "id": event_id,
            "camera": "camera3",
            "label": "person",
            "current_zones": [],
            "box": [x_min, y_min, x_max, y_max],
            "area": (x_max - x_min) * (y_max - y_min),
            "region": [x_min - 20, y_min - 20, x_max + 20, y_max + 20],
            "frame_time": time.time(),
            "top_score": 0.85
        }
    }
    client.publish(EVENT_TOPIC, json.dumps(payload))
    print(f"Published event: '{event_type}' for track '{event_id}' at box {payload['after']['box']}")

def main():
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    print(f"Connecting to test broker at {MQTT_HOST}:{MQTT_PORT}...")
    try:
        client.connect(MQTT_HOST, MQTT_PORT, 60)
    except Exception as e:
        print(f"Connection failed: {e}. Make sure Docker Compose (MQTT) is running!")
        return

    event_id = "test-loitering-track-101"
    
    # 1. Simulate entry (inside zone)
    # Custom zone coordinates: [[100, 100], [500, 100], [500, 400], [100, 400]]
    # Person box: x_min=150, y_min=150, x_max=200, y_max=300 (bottom-center = 175, 300 - inside zone)
    print("\n--- Simulating zone entry ---")
    publish_event(client, "new", event_id, 150, 150, 200, 300)
    time.sleep(1)

    # 2. Simulate loitering updates for 12 seconds
    print("\n--- Simulating 12 seconds of zone updates ---")
    for i in range(12):
        # Slightly jitter the box coords to simulate real video tracking updates
        x_off = i * 2
        publish_event(client, "update", event_id, 150 + x_off, 150, 200 + x_off, 300)
        time.sleep(1)

    # 3. Simulate exit
    print("\n--- Simulating zone exit ---")
    publish_event(client, "end", event_id, 150, 150, 200, 300)
    
    client.disconnect()
    print("\nMock test run completed.")

if __name__ == '__main__':
    main()
