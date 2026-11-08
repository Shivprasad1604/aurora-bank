@echo off
REM Start the demo: Docker Desktop, backend, Cloudflare tunnel, Vercel redeploy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\demo-start.ps1" %*
pause
