@echo off
cd /d d:\surveillance-ok
echo Starting Frigate and MQTT...
docker compose up -d
echo.
echo Frigate is starting. 
echo Access the interface at http://localhost:5000
pause
