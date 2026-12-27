@echo off
setlocal
cd /d "%~dp0.."
.venv\Scripts\python.exe scripts\area_data.py %*
pause
