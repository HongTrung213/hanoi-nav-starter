@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python venv not found.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" ".\scripts\test_nav_ui_v010.py"
if errorlevel 1 (
  echo.
  echo [FAILED] Navigation UI v0.10 smoke test failed.
  pause
  exit /b 1
)
echo.
echo [OK] Navigation UI v0.10 smoke test completed.
echo Open: http://127.0.0.1:8088/ui
pause
