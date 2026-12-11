@echo off
title MerrickBro Monitor Setup
echo ^> INSTALLING PYTHON PACKAGES
py -m pip install --upgrade -r "%~dp0requirements.txt" || python -m pip install --upgrade -r "%~dp0requirements.txt"
if not exist "%~dp0tools" mkdir "%~dp0tools"
echo.
echo ^> DONE. Run start.bat to launch.
pause
