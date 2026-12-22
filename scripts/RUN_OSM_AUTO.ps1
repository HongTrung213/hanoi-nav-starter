$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (!(Test-Path '.venv\Scripts\python.exe')) { throw '.venv not found. Run RUN_TIMBUS_AUTO.bat first.' }
& '.\.venv\Scripts\python.exe' '.\scripts\osm_auto.py'
