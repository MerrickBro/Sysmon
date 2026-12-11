@echo off
cd /d "%~dp0"
py monitor.py --demo %* || python monitor.py --demo %*
