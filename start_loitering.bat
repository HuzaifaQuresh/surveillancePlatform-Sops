@echo off
echo Starting Loitering Detection Service...
set MQTT_HOST=localhost
set MQTT_PORT=1884
set FRIGATE_URL=http://localhost:5000
python loitering_service.py
pause
