@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "scripts\valhalla_auto.py" --force-rebuild
set ERR=%ERRORLEVEL%
if not "%ERR%"=="0" pause
exit /b %ERR%
