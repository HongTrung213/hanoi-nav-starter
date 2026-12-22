@echo off
setlocal
set "GRADLE_VERSION=9.1.0"
set "TOOLS=%USERPROFILE%\.hanoi-selfnav-tools"
set "GRADLE_HOME=%TOOLS%\gradle-%GRADLE_VERSION%"
set "ZIP=%TOOLS%\gradle-%GRADLE_VERSION%-bin.zip"
if not exist "%TOOLS%" mkdir "%TOOLS%"
if not exist "%GRADLE_HOME%\bin\gradle.bat" (
  echo [INFO] Downloading Gradle %GRADLE_VERSION% ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -UseBasicParsing 'https://services.gradle.org/distributions/gradle-%GRADLE_VERSION%-bin.zip' -OutFile '%ZIP%'"
  if errorlevel 1 exit /b 1
  echo [INFO] Extracting Gradle ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Force '%ZIP%' '%TOOLS%'"
  if errorlevel 1 exit /b 1
)
call "%GRADLE_HOME%\bin\gradle.bat" %*
endlocal
