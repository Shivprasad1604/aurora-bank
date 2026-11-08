# One-command demo start for Windows (ADR 0022). Double-click demo-start.bat, or run this file.
# Starts Docker Desktop if needed, waits for it, then runs the stack, the Cloudflare quick tunnel,
# rewrites vercel.json for the tunnel's new address and redeploys the app on Vercel.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
# Tools installed with pip/winget/npm are not always on the PATH of a fresh window.
$env:Path = "$env:APPDATA\Python\Python310\Scripts;$env:LOCALAPPDATA\Microsoft\WinGet\Links;$env:APPDATA\npm;${env:ProgramFiles(x86)}\cloudflared;$env:ProgramFiles\cloudflared;$env:Path"

function Test-Docker { docker info *> $null; return ($LASTEXITCODE -eq 0) }

if (-not (Test-Path "infra\compose\.env.tunnel")) {
  Write-Host "First run: create the secrets file once (see docs/ops/deployment.md):" -ForegroundColor Yellow
  Write-Host "  python tools\tunnel_demo.py env --app-url https://<your-project>.vercel.app"
  exit 1
}

if (-not (Test-Docker)) {
  $exe = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
  if (-not (Test-Path $exe)) { Write-Host "Docker Desktop is not installed." -ForegroundColor Red; exit 1 }
  Write-Host "Starting Docker Desktop (this takes a minute or two)..."
  Start-Process $exe
  $deadline = (Get-Date).AddMinutes(4)
  while (-not (Test-Docker)) {
    if ((Get-Date) -gt $deadline) { Write-Host "Docker did not become ready in 4 minutes." -ForegroundColor Red; exit 1 }
    Start-Sleep -Seconds 5
  }
}
Write-Host "Docker is ready."

python tools\tunnel_demo.py check
if ($LASTEXITCODE -ne 0) { Write-Host "Install what is marked MISSING, then run this again." -ForegroundColor Red; exit 1 }

python tools\tunnel_demo.py start @args
exit $LASTEXITCODE
