@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run scripts\RUN_TIMBUS_AUTO.bat first.
  pause
  exit /b 1
)

echo ============================================================
echo Hanoi OSM Auto Pipeline v0.5
echo - starts PostGIS if needed
echo - derives pilot bbox from Timbus stops
echo - downloads Vietnam OSM from Geofabrik
echo - extracts Hanoi pilot with osmium Docker
echo - imports roads/lane tags/sign/camera seeds into PostGIS
echo ============================================================

".venv\Scripts\python.exe" ".\scripts\osm_auto.py"
set ERR=%ERRORLEVEL%

echo.
if not "%ERR%"=="0" (
  echo [FAILED] OSM pipeline exited with code %ERR%.
) else (
  echo [OK] See out\osm\summary.json
)
pause
exit /b %ERR%
