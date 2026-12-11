@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw monitor.py %*) || (start "" pythonw monitor.py %*)
