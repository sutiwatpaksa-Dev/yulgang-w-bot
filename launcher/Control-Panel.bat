@echo off
setlocal EnableExtensions
rem Yulgang control panel launcher (D39): opens the local web page, starting the panel first if needed.
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "URL=http://127.0.0.1:8765"
set "WSL_UTF8=1"

if not exist "%ROOT%\configs\control.local.yaml" (
  echo ERROR: configs\control.local.yaml not found.
  echo Copy configs\control.example.yaml to configs\control.local.yaml, edit it, then run this again.
  echo See docs\control.md
  pause
  endlocal
  exit /b 1
)

call :probe
if "%UP%"=="1" (
  echo The control panel is already running. Opening the browser ...
  start "" "%URL%/"
  endlocal
  exit /b 0
)

echo Starting the control panel in a minimized window titled 'Yulgang Control' ...
start "Yulgang Control" /min "%~dp0run-control.bat"

set /a TRIES=0
:wait
set /a TRIES+=1
call :probe
if "%UP%"=="1" goto :ready
if %TRIES% GEQ 45 goto :timeout
timeout /t 2 /nobreak >nul
goto :wait

:ready
echo Control panel is up. Opening the browser ...
start "" "%URL%/"
endlocal
exit /b 0

:timeout
echo ERROR: the control panel did not answer within 90 seconds.
echo Look at the 'Yulgang Control' window in the taskbar for the reason (exit code 1 = another panel/fleet is
echo running or the port is busy, 3 = bad configs\control.local.yaml). See docs\control.md
pause
endlocal
exit /b 1

:probe
rem sets UP: 1 = /healthz answered, 0 = not
set "UP=0"
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri '%URL%/healthz'; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>nul
if "%ERRORLEVEL%"=="0" set "UP=1"
exit /b 0
