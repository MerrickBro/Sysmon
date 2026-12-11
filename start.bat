@echo off
cd /d "%~dp0"
if exist "%~dp0Sysmon.exe" (start "" "%~dp0Sysmon.exe" %*) else (where pyw >nul 2>nul && (start "" pyw monitor.py %*) || (start "" pythonw monitor.py %*))
