@echo off
rem Everything for the southern map: data, routing, and the pack for the phone app. Needs Docker Desktop.
setlocal
cd /d "%~dp0.."
set REGION=south
set PY=.venv\Scripts\python.exe
if not exist data\dem\south.npy %PY% scripts\get_elevation.py || goto end
%PY% scripts\area_data.py download outline extract roads basemap sea places || goto end
%PY% scripts\valhalla_auto.py --force-rebuild || goto end
%PY% scripts\transit.py || goto end
%PY% scripts\indoor.py || goto end
%PY% scripts\area_data.py index || goto end
%PY% scripts\build_offline_pack.py
:end
pause
