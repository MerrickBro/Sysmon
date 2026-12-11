@echo off
cd /d "%~dp0"
py monitor.py --list-sensors || python monitor.py --list-sensors
pause
