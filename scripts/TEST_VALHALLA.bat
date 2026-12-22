@echo off
setlocal
cd /d "%~dp0.."

echo [STATUS]
curl.exe -s http://127.0.0.1:8002/status
echo.
echo.
echo [ROUTE TEST]
curl.exe -s -X POST "http://127.0.0.1:8002/route" ^
  -H "Content-Type: application/json" ^
  --data "{\"locations\":[{\"lat\":21.0722,\"lon\":105.7730},{\"lat\":21.0285,\"lon\":105.8542}],\"costing\":\"auto\",\"units\":\"kilometers\"}"
echo.
pause
