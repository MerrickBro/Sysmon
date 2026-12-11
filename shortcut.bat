@echo off
rem --== DESKTOP SHORTCUT WITH THE SYSMON ICON ==--
cd /d "%~dp0"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Sysmon.lnk'); $s.TargetPath='%~dp0start.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0assets\sysmon.ico'; $s.WindowStyle=7; $s.Save()"
echo ^> Shortcut added to your desktop.
pause
