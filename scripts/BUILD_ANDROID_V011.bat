@echo off
setlocal
cd /d "%~dp0..\android"
echo ============================================================
echo Hanoi SelfNav Android v0.11 - debug APK build
echo ============================================================
call gradlew.bat assembleDebug
if errorlevel 1 (
  echo.
  echo [FAILED] Android build failed.
  echo Open the android folder in Android Studio to inspect Gradle/SDK setup.
  pause
  exit /b 1
)
echo.
echo [OK] APK: android\app\build\outputs\apk\debug\app-debug.apk
start "" "%CD%\app\build\outputs\apk\debug"
pause
