@echo off
REM Stop the demo tunnel and containers (data is kept).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\demo-stop.ps1"
pause
