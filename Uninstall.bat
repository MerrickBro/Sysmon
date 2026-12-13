@echo off
rem --== REMOVE SYSMON FROM THIS PC (ASKS FIRST) ==--
cd /d "%~dp0"
if exist "%~dp0Sysmon.exe" (start "" "%~dp0Sysmon.exe" --uninstall) else (where pyw >nul 2>nul && (start "" pyw monitor.py --uninstall) || (start "" pythonw monitor.py --uninstall))
