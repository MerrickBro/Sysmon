@echo off
cd /d "%~dp0"
py monitor.py --list-monitors || python monitor.py --list-monitors
pause
