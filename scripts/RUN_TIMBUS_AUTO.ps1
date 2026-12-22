$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 scripts/timbus_auto.py @args
} else {
    & python scripts/timbus_auto.py @args
}
