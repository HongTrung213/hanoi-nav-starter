@echo off
setlocal
cd /d "%~dp0.."
docker compose up -d db || exit /b 1
.venv\Scripts\python.exe scripts\basemap_import.py
pause
