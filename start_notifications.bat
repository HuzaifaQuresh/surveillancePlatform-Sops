@echo off
echo ========================================
echo Frigate Notification Service
echo ========================================
echo.

cd /d "%~dp0"

REM Check if .env.notifications exists
if not exist ".env.notifications" (
    echo ERROR: .env.notifications file not found!
    echo.
    echo Please copy .env.notifications.example to .env.notifications
    echo and configure your settings.
    echo.
    pause
    exit /b 1
)

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo.
    echo Please install Python 3.8 or higher from https://www.python.org
    echo.
    pause
    exit /b 1
)

echo Checking dependencies...
pip install -q -r requirements-notifications.txt

echo.
echo Starting notification service...
echo Press Ctrl+C to stop
echo.

python notification_service.py

pause
