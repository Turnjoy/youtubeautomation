@echo off
setlocal
cd /d "%~dp0" || exit /b 1

if not exist "%CD%\logs\scheduler" mkdir "%CD%\logs\scheduler"
for /f %%I in ('powershell.exe -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set "RUN_STAMP=%%I"
if not defined RUN_STAMP set "RUN_STAMP=unknown"
set "RUN_LOG=%CD%\logs\scheduler\daily-relay-%RUN_STAMP%.log"

call :run_relay >> "%RUN_LOG%" 2>&1
set "RUN_RESULT=%ERRORLEVEL%"
>> "%RUN_LOG%" echo.
>> "%RUN_LOG%" echo Relay finished at %DATE% %TIME% with exit code %RUN_RESULT%.
exit /b %RUN_RESULT%

:run_relay
echo Awakening Daily Relay started at %DATE% %TIME%.
echo Workspace: %CD%
set "YOUTUBE_CLIENT_SECRET_FILE=C:\Users\USER\Downloads\client_secret_727637528927-euoui1bm77a9l7fsbeu76dm9k4inqb5c.apps.googleusercontent.com.json"
where.exe ffmpeg >nul 2>&1
if errorlevel 1 (
  echo ERROR: ffmpeg is not available on PATH. Install FFmpeg and ffprobe before running the relay.
  exit /b 2
)
where.exe ffprobe >nul 2>&1
if errorlevel 1 (
  echo ERROR: ffprobe is not available on PATH. Install FFmpeg and ffprobe before running the relay.
  exit /b 2
)
"C:\Python314\python.exe" -u run.py --episode 2 --upload
exit /b %ERRORLEVEL%
