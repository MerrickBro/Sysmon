@echo off
rem --== BUILD Sysmon.exe WITH PYINSTALLER ==--
cd /d "%~dp0"
py -m pip install --upgrade -r requirements.txt pyinstaller || python -m pip install --upgrade -r requirements.txt pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --noconsole --name Sysmon --icon assets\sysmon.ico --add-data "ui;ui" --add-data "assets;assets" --collect-all webview --hidden-import pystray._win32 monitor.py
echo.
echo ^> Built dist\Sysmon.exe. Copy it into this folder (next to config.json) to use it.
pause
