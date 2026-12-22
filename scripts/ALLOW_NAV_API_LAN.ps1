$ErrorActionPreference = 'Stop'
$ruleName = 'Hanoi SelfNav API 8088'
$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if (-not $existing) {
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8088 | Out-Null
    Write-Host "[OK] Windows Firewall rule created for TCP 8088."
} else {
    Write-Host "[OK] Windows Firewall rule already exists."
}
