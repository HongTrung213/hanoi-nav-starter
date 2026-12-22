$ErrorActionPreference = "Stop"
$BaseUrl = "http://127.0.0.1:8088"
$OutFile = Join-Path (Resolve-Path ".") "out\navigation_route_test.json"
$OutDir = Split-Path -Parent $OutFile
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }

Write-Host "[1/3] Health"
$health = Invoke-RestMethod -Method Get -Uri "$BaseUrl/health"
$health | ConvertTo-Json -Depth 20 -Compress | Write-Host
if (-not $health.ok) { throw "Navigation API health check failed." }

Write-Host "`n[2/3] Motorcycle route"
$payload = [ordered]@{
    origin = [ordered]@{ lat = 21.0723; lon = 105.7732 }
    destination = [ordered]@{ lat = 21.0285; lon = 105.8542 }
    mode = "motorcycle"
    language = "vi-VN"
}
$jsonBody = $payload | ConvertTo-Json -Depth 10 -Compress

try {
    $route = Invoke-RestMethod `
        -Method Post `
        -Uri "$BaseUrl/api/navigation/route" `
        -ContentType "application/json; charset=utf-8" `
        -Body $jsonBody
}
catch {
    $detail = $_.ErrorDetails.Message
    if ($detail) { throw "Route API error: $detail" }
    throw
}

$route | ConvertTo-Json -Depth 100 | Set-Content -Encoding utf8 $OutFile
Write-Host "Saved: out\navigation_route_test.json"

Write-Host "`n[3/3] Basic response summary"
if ($route.detail) { throw ("API error: " + ($route.detail | ConvertTo-Json -Compress -Depth 20)) }

$summary = [PSCustomObject]@{
    distance_km   = if ($null -ne $route.summary.distance_m) { [math]::Round([double]$route.summary.distance_m / 1000, 3) } else { $null }
    duration_min  = if ($null -ne $route.summary.duration_s) { [math]::Round([double]$route.summary.duration_s / 60, 1) } else { $null }
    maneuvers     = @($route.maneuvers).Count
    lane_guidance = @($route.lane_guidance).Count
    speed_limits  = @($route.speed_limits).Count
    events        = @($route.events).Count
}
$summary | Format-List

Write-Host "`n[OK] Navigation route test completed."
