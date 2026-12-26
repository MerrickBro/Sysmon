@echo off
rem --== RUN AT LOGON WITH ADMIN RIGHTS (NEEDED FOR PRESENTMON FPS) ==--
schtasks /Create /TN "Sysmon" /TR "\"%~dp0start.bat\"" /SC ONLOGON /RL HIGHEST /F && schtasks /Delete /TN "MerrickBro Monitor" /F >nul 2>&1
pause
