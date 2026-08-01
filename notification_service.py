"""
Frigate Notification Service
Sends email and SMS notifications when weapons are detected by Frigate
"""

import json
import logging
import os
import smtplib
import time
from datetime import datetime
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import paho.mqtt.client as mqtt
import requests
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration from environment variables
MQTT_HOST = os.getenv('MQTT_HOST', 'localhost')
MQTT_PORT = int(os.getenv('MQTT_PORT', '1883'))
MQTT_USERNAME = os.getenv('MQTT_USERNAME', '')
MQTT_PASSWORD = os.getenv('MQTT_PASSWORD', '')

# Email configuration
EMAIL_ENABLED = os.getenv('EMAIL_ENABLED', 'true').lower() == 'true'
SMTP_SERVER = os.getenv('SMTP_SERVER', 'smtp.gmail.com')
SMTP_PORT = int(os.getenv('SMTP_PORT', '587'))
SMTP_USERNAME = os.getenv('SMTP_USERNAME', '')
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
EMAIL_FROM = os.getenv('EMAIL_FROM', SMTP_USERNAME)
EMAIL_TO = os.getenv('EMAIL_TO', '').split(',')

# SMS configuration (using Twilio)
SMS_ENABLED = os.getenv('SMS_ENABLED', 'false').lower() == 'true'
TWILIO_ACCOUNT_SID = os.getenv('TWILIO_ACCOUNT_SID', '')
TWILIO_AUTH_TOKEN = os.getenv('TWILIO_AUTH_TOKEN', '')
TWILIO_FROM_NUMBER = os.getenv('TWILIO_FROM_NUMBER', '')
SMS_TO_NUMBERS = os.getenv('SMS_TO_NUMBERS', '').split(',')

# WhatsApp configuration (using Twilio)
WHATSAPP_ENABLED = os.getenv('WHATSAPP_ENABLED', 'false').lower() == 'true'

# Frigate configuration
FRIGATE_URL = os.getenv('FRIGATE_URL', 'http://192.168.51.72:5001')
WATCHED_OBJECTS = os.getenv('WATCHED_OBJECTS', 'knife,weapons').split(',')
COOLDOWN_SECONDS = int(os.getenv('COOLDOWN_SECONDS', '60'))

# Track last notification time to avoid spam
last_notification_time = {}


def send_email(subject, body, image_path=None):
    """Send email notification with optional image attachment"""
    if not EMAIL_ENABLED or not SMTP_USERNAME or not SMTP_PASSWORD:
        logger.warning("Email not configured properly")
        return False
    
    try:
        msg = MIMEMultipart()
        msg['From'] = EMAIL_FROM
        msg['To'] = ', '.join(EMAIL_TO)
        msg['Subject'] = subject
        
        # Add body
        msg.attach(MIMEText(body, 'html'))
        
        # Add image if provided
        if image_path and os.path.exists(image_path):
            with open(image_path, 'rb') as f:
                img = MIMEImage(f.read())
                img.add_header('Content-Disposition', 'attachment', filename=os.path.basename(image_path))
                msg.attach(img)
        
        # Send email
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(msg)
        
        logger.info(f"Email sent successfully to {EMAIL_TO}")
        return True
    except Exception as e:
        logger.error(f"Failed to send email: {e}")
        return False


def send_sms(message):
    """Send SMS notification using Twilio"""
    if not SMS_ENABLED or not TWILIO_ACCOUNT_SID or not TWILIO_AUTH_TOKEN:
        logger.warning("SMS not configured properly")
        return False
    
    try:
        from twilio.rest import Client
        
        client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
        
        for to_number in SMS_TO_NUMBERS:
            if to_number.strip():
                message_obj = client.messages.create(
                    body=message,
                    from_=TWILIO_FROM_NUMBER,
                    to=to_number.strip()
                )
                logger.info(f"SMS sent to {to_number}: {message_obj.sid}")
        
        return True
    except ImportError:
        logger.error("Twilio library not installed. Install with: pip install twilio")
        return False
    except Exception as e:
        logger.error(f"Failed to send SMS: {e}")
        return False


def send_whatsapp(message):
    """Send WhatsApp notification using Twilio"""
    if not WHATSAPP_ENABLED or not TWILIO_ACCOUNT_SID or not TWILIO_AUTH_TOKEN:
        logger.warning("WhatsApp not configured properly")
        return False
    
    try:
        from twilio.rest import Client
        
        client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
        
        for to_number in SMS_TO_NUMBERS:
            if to_number.strip():
                message_obj = client.messages.create(
                    body=message,
                    from_=f'whatsapp:{TWILIO_FROM_NUMBER}',
                    to=f'whatsapp:{to_number.strip()}'
                )
                logger.info(f"WhatsApp sent to {to_number}: {message_obj.sid}")
        
        return True
    except ImportError:
        logger.error("Twilio library not installed. Install with: pip install twilio")
        return False
    except Exception as e:
        logger.error(f"Failed to send WhatsApp: {e}")
        return False


def get_snapshot_url(camera_name, event_id):
    """Get snapshot URL from Frigate"""
    return f"{FRIGATE_URL}/api/events/{event_id}/snapshot.jpg"


def download_snapshot(url, save_path):
    """Download snapshot from Frigate"""
    try:
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            with open(save_path, 'wb') as f:
                f.write(response.content)
            return True
        return False
    except Exception as e:
        logger.error(f"Failed to download snapshot: {e}")
        return False


def should_send_notification(camera_name, object_type):
    """Check if enough time has passed since last notification"""
    key = f"{camera_name}_{object_type}"
    current_time = time.time()
    
    if key in last_notification_time:
        time_diff = current_time - last_notification_time[key]
        if time_diff < COOLDOWN_SECONDS:
            logger.info(f"Cooldown active for {key}. {COOLDOWN_SECONDS - time_diff:.0f}s remaining")
            return False
    
    last_notification_time[key] = current_time
    return True


def on_connect(client, userdata, flags, rc, properties=None):
    """Callback when connected to MQTT broker"""
    if rc == 0:
        logger.info("Connected to MQTT broker successfully")
        # Subscribe to Frigate events
        client.subscribe("frigate/events")
        logger.info("Subscribed to frigate/events")
    else:
        logger.error(f"Failed to connect to MQTT broker. Return code: {rc}")


def on_message(client, userdata, msg):
    """Callback when MQTT message is received"""
    try:
        payload = json.loads(msg.payload.decode())
        
        # Check if this is a new event
        if payload.get('type') != 'new':
            return
        
        # Get event details
        after = payload.get('after', {})
        object_type = after.get('label', '').lower()
        camera_name = after.get('camera', 'Unknown')
        event_id = after.get('id', '')
        score = after.get('score', 0)
        
        # Check if this is a watched object
        if object_type not in [obj.strip().lower() for obj in WATCHED_OBJECTS]:
            return
        
        logger.info(f"🚨 ALERT: {object_type} detected on {camera_name} (confidence: {score:.2%})")
        
        # Check cooldown
        if not should_send_notification(camera_name, object_type):
            return
        
        # Prepare notification
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        subject = f"🚨 SECURITY ALERT: {object_type.upper()} Detected!"
        
        body = f"""
        <html>
        <body>
            <h2 style="color: red;">⚠️ SECURITY ALERT</h2>
            <p><strong>Object Detected:</strong> {object_type.upper()}</p>
            <p><strong>Camera:</strong> {camera_name}</p>
            <p><strong>Confidence:</strong> {score:.1%}</p>
            <p><strong>Time:</strong> {timestamp}</p>
            <p><strong>Event ID:</strong> {event_id}</p>
            <hr>
            <p>View event: <a href="{FRIGATE_URL}/events/{event_id}">{FRIGATE_URL}/events/{event_id}</a></p>
        </body>
        </html>
        """
        
        sms_message = f"🚨 ALERT: {object_type.upper()} detected on {camera_name} at {timestamp}. Confidence: {score:.1%}"
        
        # Download snapshot
        snapshot_path = None
        if event_id:
            snapshot_url = get_snapshot_url(camera_name, event_id)
            snapshot_path = f"/tmp/frigate_snapshot_{event_id}.jpg"
            download_snapshot(snapshot_url, snapshot_path)
        
        logger.info(f"✅ ALERT TRIGGERED: {object_type.upper()} on {camera_name}. Sending notifications...")

        # Send notifications
        if EMAIL_ENABLED:
            if SMTP_PASSWORD == 'your-gmail-app-password-here':
                logger.error("❌ EMAIL ALERTS FAILED: SMTP_PASSWORD is not set in .env file. Please check 'd:\\sms-vision-ai-surveillance-dev\\.env'")
            else:
                if send_email(subject, body, snapshot_path):
                    logger.info("✅ Email sent successfully")
                else:
                    logger.error("❌ Failed to send email")
        
        if SMS_ENABLED:
            send_sms(sms_message)
        
        if WHATSAPP_ENABLED:
            send_whatsapp(sms_message)
        
        # Clean up snapshot
        if snapshot_path and os.path.exists(snapshot_path):
            try:
                os.remove(snapshot_path)
            except:
                pass
                
    except Exception as e:
        logger.error(f"Error processing message: {e}")


def on_disconnect(client, userdata, disconnect_flags, rc, properties=None):
    """Callback when disconnected from MQTT broker"""
    if rc != 0:
        logger.warning(f"Unexpected disconnection from MQTT broker. Return code: {rc}")
        logger.info("Attempting to reconnect...")


def main():
    """Main function to start the notification service"""
    logger.info("Starting Frigate Notification Service...")
    logger.info(f"MQTT Broker: {MQTT_HOST}:{MQTT_PORT}")
    logger.info(f"Watching for objects: {WATCHED_OBJECTS}")
    logger.info(f"Email notifications: {'Enabled' if EMAIL_ENABLED else 'Disabled'}")
    logger.info(f"SMS notifications: {'Enabled' if SMS_ENABLED else 'Disabled'}")
    logger.info(f"WhatsApp notifications: {'Enabled' if WHATSAPP_ENABLED else 'Disabled'}")
    
    # Create MQTT client
    try:
        from paho.mqtt.enums import CallbackAPIVersion
        client = mqtt.Client(CallbackAPIVersion.VERSION2)
    except ImportError:
        # Fallback for older paho-mqtt versions
        client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.on_disconnect = on_disconnect
    
    # Set username and password if provided
    if MQTT_USERNAME and MQTT_PASSWORD:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
    
    # Connect to MQTT broker
    try:
        client.connect(MQTT_HOST, MQTT_PORT, 60)
        logger.info("Notification service is running. Press Ctrl+C to stop.")
        client.loop_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down notification service...")
        client.disconnect()
    except Exception as e:
        logger.error(f"Failed to connect to MQTT broker: {e}")


if __name__ == "__main__":
    main()
