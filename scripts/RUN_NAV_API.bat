@echo off
setlocal
cd /d "%~dp0.."
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\RUN_NAV_API.ps1" %*
if errorlevel 1 (
  echo.
  echo [FAILED] Navigation API exited with code %errorlevel%.
  pause
)
