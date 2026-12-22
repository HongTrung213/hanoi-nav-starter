@echo off
setlocal
cd /d "%~dp0.."

echo ============================================================
echo Hanoi Valhalla Admin Fix v0.6.1
echo - NO OSM download
echo - admins.sqlite from full Vietnam PBF
echo - rebuilds Hanoi graph only
echo ============================================================

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" "scripts\valhalla_fix_admin.py"
set ERR=%ERRORLEVEL%
if not "%ERR%"=="0" (
  echo.
  echo [FAILED] Valhalla admin fix exited with code %ERR%.
  pause
  exit /b %ERR%
)

echo.
echo [OK] Valhalla admin fix completed.
echo API: http://127.0.0.1:8002/status
echo Test output: out\valhalla\route_test_after_admin_fix.json
pause
