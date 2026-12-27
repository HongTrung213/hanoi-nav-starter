param([ValidateSet("north", "south")] [string] $Region = "north")
$ErrorActionPreference = "Stop"
$env:REGION = $Region
$env:VALHALLA_DIR = if ($Region -eq "north") { "./data/valhalla" } else { "./data/valhalla-$Region" }
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Py = Join-Path $Root ".venv\Scripts\python.exe"

Write-Host "============================================================"
Write-Host "TrGIS API"
Write-Host "- own stack: Valhalla + PostGIS"
Write-Host "- route + realtime session + Web Map UI + GPS progress + reroute"
Write-Host "============================================================"

if (!(Test-Path $Py)) {
  throw "Python venv not found: $Py. Run the existing setup/Timbus script first."
}

Write-Host "+ docker compose up -d db"
Push-Location $Root
try {
  docker compose up -d db | Out-Host
  Write-Host "+ ensure Valhalla is running"
  docker compose -f docker-compose.yml -f docker-compose.valhalla.yml up -d valhalla | Out-Host

  Write-Host "+ install Navigation API dependencies"
  & $Py -m pip install -r (Join-Path $Root "requirements-navigation.txt")
  if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

  $env:PYTHONPATH = $Root
  $env:VALHALLA_URL = "http://127.0.0.1:8002"

  Write-Host ""
  Write-Host "[OK] Starting API: http://127.0.0.1:8088"
  Write-Host "[INFO] Swagger: http://127.0.0.1:8088/docs"
  Write-Host "[INFO] Web UI : http://127.0.0.1:8088/ui"
  Write-Host "[INFO] Keep this window open while testing."
  Write-Host ""
  & $Py -m uvicorn app.nav_api:app --host 0.0.0.0 --port 8088
}
finally {
  Pop-Location
}
