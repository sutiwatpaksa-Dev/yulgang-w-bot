@echo off
setlocal EnableExtensions
rem Yulgang fleet menu (D35). Non-interactive: Fleet-Menu.bat list|status|run|stop
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "DISTRO=Ubuntu-24.04"
set "WSL_UTF8=1"
set "FLEETPAT=[y]gvenv/bin/python -m bot.fleet run"

if /i "%~1"=="list" call :do_list & goto :eof_nopause
if /i "%~1"=="status" call :do_status & goto :eof_nopause
if /i "%~1"=="run" call :do_run & goto :eof_nopause
if /i "%~1"=="stop" call :do_stop & goto :eof_nopause

:menu
cls
title Yulgang Fleet - Menu
echo ============================================
echo   Yulgang Fleet - Menu
echo ============================================
echo   [1] List emulator instances
echo   [2] Show fleet status
echo   [3] Run the fleet (new window 'Yulgang Fleet')
echo   [4] Stop the fleet safely
echo   [0] Exit
echo ============================================
choice /c 12340 /n /m "Select: "
set "SEL=%ERRORLEVEL%"
if "%SEL%"=="1" call :do_list
if "%SEL%"=="2" call :do_status
if "%SEL%"=="3" call :do_run
if "%SEL%"=="4" call :do_stop
if "%SEL%"=="5" goto :eof_nopause
echo.
pause
goto :menu

:eof_nopause
endlocal
exit /b 0

rem ---------------------------------------------------------------
:need_config
rem sets CFGOK: 1 = config present, 0 = missing
set "CFGOK=1"
if not exist "%ROOT%\configs\fleet.local.yaml" (
  set "CFGOK=0"
  echo ERROR: configs\fleet.local.yaml not found.
  echo Copy configs\fleet.example.yaml to configs\fleet.local.yaml and edit it. See docs\fleet.md
)
exit /b 0

:isrunning
rem sets FLEETRUN: 0 = not running, 1 = running, 2 = WSL error
set "FLEETRUN=2"
wsl -d %DISTRO% -u root -- pgrep -f "%FLEETPAT%" >nul 2>nul
if "%ERRORLEVEL%"=="0" set "FLEETRUN=1"
if "%ERRORLEVEL%"=="1" set "FLEETRUN=0"
exit /b 0

:cli
wsl -d %DISTRO% -u root --cd "%ROOT%" -- env PYTHONPATH=. /opt/ygvenv/bin/python -m bot.fleet %*
exit /b %ERRORLEVEL%

:do_list
call :need_config
if "%CFGOK%"=="0" exit /b 1
call :cli list
echo.
echo New accounts: the character profile (class, gender) is chosen only when creating an instance:
echo   python -m bot.fleet create N --class random --gender random   (see docs\fleet.md). Not asked when running.
exit /b 0

:do_status
call :need_config
if "%CFGOK%"=="0" exit /b 1
call :isrunning
if "%FLEETRUN%"=="1" echo Fleet process: RUNNING in WSL
if "%FLEETRUN%"=="0" echo Fleet process: not running
if "%FLEETRUN%"=="2" echo Fleet process: UNKNOWN (cannot talk to WSL)
echo.
call :cli status
exit /b 0

:do_run
call :need_config
if "%CFGOK%"=="0" exit /b 1
call :isrunning
if "%FLEETRUN%"=="2" (
  echo ERROR: cannot talk to WSL distro %DISTRO%.
  exit /b 1
)
if "%FLEETRUN%"=="1" (
  echo A fleet is ALREADY running. Refusing to start a second one.
  echo Use option 4 to stop it first.
  exit /b 1
)
echo Starting the fleet in a new window titled 'Yulgang Fleet' ...
start "Yulgang Fleet" "%~dp0run-fleet.bat"
exit /b 0

:do_stop
call :need_config
if "%CFGOK%"=="0" exit /b 1
call :cli stop
echo The orchestrator stops every bot with a stop file, then exits (about 1 minute).
echo Check progress with option 2.
exit /b 0
