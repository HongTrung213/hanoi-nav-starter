@echo off
setlocal
cd /d "%~dp0.."
.venv\Scripts\python.exe scripts\north_data.py %*
pause
