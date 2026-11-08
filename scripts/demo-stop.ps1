# Stops the tunnel and the demo containers. Data is kept (Docker volumes), so the next start is fast.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:Path = "$env:APPDATA\Python\Python310\Scripts;$env:Path"
python tools\tunnel_demo.py stop
Write-Host "Stopped. Docker Desktop itself is left running; quit it from the tray if you want the memory back."
