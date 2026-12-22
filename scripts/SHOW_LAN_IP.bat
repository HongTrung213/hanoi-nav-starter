@echo off
echo ============================================================
echo Backend LAN setup for Hanoi SelfNav Android
echo ============================================================
echo API on this PC should already be running on port 8088.
echo.
echo IPv4 addresses:
ipconfig | findstr /i "IPv4"
echo.
echo On the Android phone set Backend URL to:
echo   http://YOUR_PC_IPV4:8088
echo Example:
echo   http://192.168.1.20:8088
echo.
echo Phone and PC must be on the same LAN/Wi-Fi.
pause
