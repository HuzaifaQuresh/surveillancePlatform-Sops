@echo off
cd /d d:\surveillance-ok
echo Stopping Frigate and MQTT...
docker compose down
echo.
echo Frigate has stopped.
pause
