#!/usr/bin/env python3
"""
DEPRECATED — Do not use as the primary loitering path.

Enterprise loitering is now implemented natively inside Frigate:
  - Zone dwell candidacy: frigate/track/tracked_object.py
  - Verification / cooldown / risk: frigate/behavior/loitering/
  - Review severity=loitering + /loitering UI
  - WebPush for loitering/intrusion reviews

This sidecar re-implements point-in-polygon and dwell timers and can
produce conflicting alerts. Kept only for reference / migration.
"""

import json
import logging
import os
import time
from datetime import datetime
import requests
import paho.mqtt.client as mqtt
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("loitering_detector")
logger.warning(
    "loitering_service.py is DEPRECATED. Use Frigate native loitering "
    "(zone.loitering + /loitering review). This process should not run in production."
)

# Configuration Constants
MQTT_HOST = os.getenv('MQTT_HOST', 'localhost')
MQTT_PORT = int(os.getenv('MQTT_PORT', '1883'))
MQTT_USERNAME = os.getenv('MQTT_USERNAME', '')
MQTT_PASSWORD = os.getenv('MQTT_PASSWORD', '')
FRIGATE_URL = os.getenv('FRIGATE_URL', 'http://localhost:5000')

CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'loitering_config.json')

# Global service state
config = {}
active_tracks = {}
last_alert_times = {}  # Cooldown tracker (camera: zone -> timestamp)

def load_config():
    """Load configuration from JSON file"""
    global config
    try:
        with open(CONFIG_PATH, 'r') as f:
            config = json.load(f)
        logger.info("Configuration loaded successfully")
    except Exception as e:
        logger.error(f"Failed to load configuration from {CONFIG_PATH}: {e}")
        # Default fallback config
        config = {
            "cameras": {},
            "default_loitering_threshold_seconds": 15,
            "cooldown_seconds": 30,
            "notification": {
                "console_log": True,
                "email_enabled": False,
                "sms_enabled": False
            }
        }

def save_snapshot(event_id, camera):
    """Retrieve snapshot from Frigate API and save locally for verification"""
    url = f"{FRIGATE_URL}/api/events/{event_id}/snapshot.jpg"
    try:
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            os.makedirs('debug/loitering_alerts', exist_ok=True)
            filename = f"debug/loitering_alerts/{camera}_{event_id}_{int(time.time())}.jpg"
            with open(filename, 'wb') as f:
                f.write(response.content)
            logger.info(f"Saved alert snapshot to {filename}")
            return filename
        else:
            logger.warning(f"Could not retrieve snapshot from {url}: HTTP {response.status_code}")
    except Exception as e:
        logger.error(f"Failed to fetch snapshot from {url}: {e}")
    return None

def point_in_polygon(x, y, poly):
    """
    Ray-casting algorithm to determine if a point (x, y) is inside a polygon poly.
    poly is a list of [x, y] vertex coordinates.
    """
    n = len(poly)
    inside = False
    p1x, p1y = poly[0]
    for i in range(n + 1):
        p2x, p2y = poly[i % n]
        if y > min(p1y, p2y):
            if y <= max(p1y, p2y):
                if x <= max(p1x, p2x):
                    if p1y != p2y:
                        xints = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
                    if p1x == p2x or x <= xints:
                        inside = not inside
        p1x, p1y = p2x, p2y
    return inside

def determine_zone(camera, box):
    """
    Determine if the bottom-center of the bounding box falls within any defined zone
    """
    # Bounding box is [x_min, y_min, x_max, y_max]
    x_min, y_min, x_max, y_max = box
    bottom_center_x = (x_min + x_max) / 2.0
    bottom_center_y = y_max

    camera_config = config.get("cameras", {}).get(camera, {})
    zones = camera_config.get("zones", {})

    for zone_name, polygon in zones.items():
        if point_in_polygon(bottom_center_x, bottom_center_y, polygon):
            return zone_name
            
    return None

def trigger_loitering_alert(event_id, track_info, dwell_time, zone):
    """Process verified loitering alert"""
    camera = track_info['camera']
    cooldown = config.get("cooldown_seconds", 30)
    
    # Check cooldown
    alert_key = f"{camera}:{zone}"
    current_time = time.time()
    if alert_key in last_alert_times:
        if current_time - last_alert_times[alert_key] < cooldown:
            logger.info(f"Alert for {alert_key} suppressed due to cooldown")
            return

    last_alert_times[alert_key] = current_time
    logger.warning(f"!!! LOITERING ALERT TRIPPED !!! Camera: {camera} | Zone: {zone} | Dwell Time: {dwell_time:.1f}s | Event ID: {event_id}")

    # Fetch snapshot
    snapshot_file = save_snapshot(event_id, camera)

    # Optional notifications (Console logs always run if console_log is true)
    if config.get("notification", {}).get("console_log", True):
        print(f"\n[ALERT - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]")
        print(f"  Event: Loitering Detected")
        print(f"  Camera: {camera}")
        print(f"  Zone: {zone}")
        print(f"  Dwell Time: {dwell_time:.1f} seconds")
        print(f"  Snapshot Saved: {snapshot_file}\n")

def process_event_message(data):
    """Handle event message parsed from MQTT"""
    event_type = data.get("type", "")
    event_id = data.get("after", {}).get("id")
    after_data = data.get("after", {})
    
    if not event_id:
        return

    # We only care about person detections
    label = after_data.get("label", "")
    if label != "person":
        return

    camera = after_data.get("camera")
    box = after_data.get("box") # [x_min, y_min, x_max, y_max]
    confidence = after_data.get("top_score", 0.0)

    # Threshold for detection confidence to limit false positive traces
    if confidence < 0.5:
        return

    # Check if the target is in a polygon zone
    zone = None
    if box:
        zone = determine_zone(camera, box)

    # If not in our custom polygon zone, fallback to Frigate's internal zones
    if not zone:
        current_zones = after_data.get("current_zones", [])
        if current_zones:
            zone = current_zones[0]

    current_time = time.time()

    if event_type == "new":
        active_tracks[event_id] = {
            "camera": camera,
            "state": "TRACKED",
            "zone": zone,
            "entry_time": current_time if zone else None,
            "last_seen": current_time,
            "loitering_triggered": False
        }
        logger.info(f"New track registered: {event_id} (Camera: {camera}, Zone: {zone})")

    elif event_type == "update":
        track = active_tracks.get(event_id)
        if not track:
            # Fallback if new event message was missed
            active_tracks[event_id] = {
                "camera": camera,
                "state": "TRACKED",
                "zone": zone,
                "entry_time": current_time if zone else None,
                "last_seen": current_time,
                "loitering_triggered": False
            }
            logger.info(f"Registered missed track on update: {event_id}")
            return

        track["last_seen"] = current_time

        # State transition evaluation
        old_zone = track["zone"]
        if zone:
            if old_zone != zone:
                # Entered a new zone
                track["zone"] = zone
                track["entry_time"] = current_time
                track["state"] = "INSIDE_ZONE"
                logger.info(f"Track {event_id} entered zone: {zone}")
            else:
                # Still in the same zone, evaluate dwell duration
                track["state"] = "TIMER_RUNNING"
                dwell_time = current_time - track["entry_time"]
                
                # Fetch loitering threshold
                camera_config = config.get("cameras", {}).get(camera, {})
                threshold = camera_config.get("loitering_threshold_seconds", config.get("default_loitering_threshold_seconds", 15))

                if dwell_time >= threshold and not track["loitering_triggered"]:
                    track["state"] = "THRESHOLD_REACHED"
                    trigger_loitering_alert(event_id, track, dwell_time, zone)
                    track["loitering_triggered"] = True
                    track["state"] = "ALERT_SENT"
        else:
            # Track is outside any zones
            if old_zone:
                logger.info(f"Track {event_id} exited zone: {old_zone}")
                track["zone"] = None
                track["entry_time"] = None
                track["state"] = "TRACKED"

    elif event_type == "end":
        # Remove from active track database
        track = active_tracks.pop(event_id, None)
        if track:
            logger.info(f"Track ended: {event_id} (Total active tracks left: {len(active_tracks)})")

def on_connect(client, userdata, flags, rc, properties=None):
    """Callback when client connects to broker"""
    if rc == 0:
        logger.info("Connected successfully to MQTT Broker")
        client.subscribe("frigate/events")
        logger.info("Subscribed to frigate/events")
    else:
        logger.error(f"Connection failed with code {rc}")

def on_message(client, userdata, msg):
    """Callback when a message is received from broker"""
    try:
        payload = msg.payload.decode('utf-8')
        data = json.loads(payload)
        process_event_message(data)
    except Exception as e:
        logger.error(f"Error handling incoming message: {e}")

def main():
    logger.info("Starting Loitering Detection Service...")
    load_config()

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    
    if MQTT_USERNAME and MQTT_PASSWORD:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)

    client.on_connect = on_connect
    client.on_message = on_message

    # Reconnect logic
    while True:
        try:
            logger.info(f"Connecting to MQTT Broker at {MQTT_HOST}:{MQTT_PORT}...")
            client.connect(MQTT_HOST, MQTT_PORT, 60)
            break
        except Exception as e:
            logger.warning(f"Connection failed: {e}. Retrying in 5 seconds...")
            time.sleep(5)

    client.loop_forever()

if __name__ == '__main__':
    main()
