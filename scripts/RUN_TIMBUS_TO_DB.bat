@echo off
setlocal
cd /d "%~dp0\.."
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 scripts\timbus_auto.py --load-db %*
) else (
  python scripts\timbus_auto.py --load-db %*
)
pause
