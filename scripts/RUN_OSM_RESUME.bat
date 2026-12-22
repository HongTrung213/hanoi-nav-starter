@echo off
setlocal
cd /d "%~dp0\.."
echo ============================================================
echo Hanoi OSM Resume v0.5.3 FAST
echo - NO Vietnam download
echo - NO Hanoi extract
echo - NO osm2pgsql re-import
echo - step-by-step commits and progress logs
echo - GiST/KNN nearest-road matching
echo ============================================================
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" ".\scripts\osm_resume.py"
if errorlevel 1 (
  echo.
  echo [FAILED] Resume failed.
  pause
  exit /b 1
)
echo.
echo [OK] OSM transform completed.
pause
