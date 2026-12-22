@echo off
setlocal
cd /d "%~dp0.."

echo ============================================================
echo Hanoi Valhalla Auto v0.6
echo - OSM + Valhalla only; NO Vietmap
echo - reuses data\osm\hanoi-pilot.osm.pbf
echo - builds graph, starts API, runs route smoke test
echo ============================================================

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run the Timbus setup once first.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" "scripts\valhalla_auto.py"
set ERR=%ERRORLEVEL%
if not "%ERR%"=="0" (
  echo.
  echo [FAILED] Valhalla pipeline exited with code %ERR%.
  pause
  exit /b %ERR%
)

echo.
echo [OK] Valhalla pipeline completed.
echo API: http://127.0.0.1:8002/status
echo Test output: out\valhalla\route_test.json
pause
