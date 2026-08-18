@echo off
cd /d "%~dp0"
python setup_models.py
python bag_detect.py
pause
