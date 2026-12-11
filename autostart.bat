@echo off
rem --== RUN AT LOGON WITH ADMIN RIGHTS (NEEDED FOR PRESENTMON FPS) ==--
schtasks /Create /TN "MerrickBro Monitor" /TR "\"%~dp0start.bat\"" /SC ONLOGON /RL HIGHEST /F
pause
