@echo off
setlocal EnableExtensions
rem Yulgang bot launcher menu. Non-interactive: Bot-Menu.bat start|stop|status|logs|captures|tests|emu|running
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "STOPFILE=%~dp0.stop"
set "DISTRO=Ubuntu-24.04"
set "WSL_UTF8=1"
set "LDCON=D:\LDPlayer\LDPlayer9\ldconsole.exe"
set "ADB=D:\LDPlayer\LDPlayer9\adb.exe"
set "BOTPAT=[y]gvenv/bin/python -m bot"

if /i "%~1"=="start" call :do_start & goto :eof_nopause
if /i "%~1"=="stop" call :do_stop & goto :eof_nopause
if /i "%~1"=="status" call :do_status & goto :eof_nopause
if /i "%~1"=="logs" call :do_logs & goto :eof_nopause
if /i "%~1"=="captures" call :do_captures & goto :eof_nopause
if /i "%~1"=="tests" call :do_tests & goto :eof_nopause
if /i "%~1"=="emu" call :do_emu & goto :eof_nopause
if /i "%~1"=="running" call :isrunning & call :report_running & goto :eof_nopause

:menu
cls
title Yulgang Bot - Menu
echo ============================================
echo   Yulgang Bot - Menu
echo ============================================
echo   [1] Start quest bot (new window)
echo   [2] Stop bot safely
echo   [3] Show status
echo   [4] Open logs folder
echo   [5] Open captures folder
echo   [6] Run tests (about 7 minutes)
echo   [7] Check emulator
echo   [0] Exit
echo ============================================
choice /c 12345670 /n /m "Select: "
set "SEL=%ERRORLEVEL%"
if "%SEL%"=="1" call :do_start
if "%SEL%"=="2" call :do_stop
if "%SEL%"=="3" call :do_status
if "%SEL%"=="4" call :do_logs
if "%SEL%"=="5" call :do_captures
if "%SEL%"=="6" call :do_tests
if "%SEL%"=="7" call :do_emu
if "%SEL%"=="8" goto :eof_nopause
echo.
pause
goto :menu

:eof_nopause
endlocal
exit /b 0

rem ---------------------------------------------------------------
:isrunning
rem sets BOTRUN: 0 = not running, 1 = running, 2 = WSL error
set "BOTRUN=2"
wsl -d %DISTRO% -u root -- pgrep -f "%BOTPAT%" >nul 2>nul
if "%ERRORLEVEL%"=="0" set "BOTRUN=1"
if "%ERRORLEVEL%"=="1" set "BOTRUN=0"
exit /b 0

:do_start
call :isrunning
if "%BOTRUN%"=="2" (
  echo ERROR: cannot talk to WSL distro %DISTRO%. Is WSL installed? See docs\launcher.md
  exit /b 1
)
if "%BOTRUN%"=="1" (
  echo A bot is ALREADY running. Refusing to start a second one.
  echo Use option 2 to stop it first.
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make-config.ps1" -Root "%ROOT%"
if errorlevel 1 exit /b 1
if exist "%STOPFILE%" del /f /q "%STOPFILE%"
echo Starting bot in a new window titled 'Yulgang Bot' ...
start "Yulgang Bot" "%~dp0run-bot.bat"
exit /b 0

:do_stop
call :isrunning
if "%BOTRUN%"=="2" (
  echo ERROR: cannot talk to WSL distro %DISTRO%.
  exit /b 1
)
if "%BOTRUN%"=="0" (
  echo No bot is running.
  if exist "%STOPFILE%" del /f /q "%STOPFILE%"
  exit /b 0
)
echo stop> "%STOPFILE%"
echo Stop requested. Waiting up to 20 seconds for the bot to exit ...
set /a WAITED=0
:stop_wait
ping -n 3 127.0.0.1 >nul
set /a WAITED+=2
call :isrunning
if "%BOTRUN%"=="0" goto :stop_ok
if %WAITED% GEQ 20 goto :stop_timeout
goto :stop_wait
:stop_ok
echo Bot stopped after about %WAITED% s.
if exist "%STOPFILE%" del /f /q "%STOPFILE%"
exit /b 0
:stop_timeout
echo Bot is STILL running after 20 s (it may be in the middle of a slow step).
echo The stop file is left in place; the bot will stop when it next checks it.
echo If it never stops, close the 'Yulgang Bot' window (the bot handles that as stop).
exit /b 1

:do_status
call :isrunning
if "%BOTRUN%"=="1" echo Bot process: RUNNING in WSL
if "%BOTRUN%"=="0" echo Bot process: not running
if "%BOTRUN%"=="2" echo Bot process: UNKNOWN (cannot talk to WSL)
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0show-status.ps1" -Root "%ROOT%"
exit /b 0

:do_logs
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"
start "" explorer "%ROOT%\logs"
exit /b 0

:do_captures
if not exist "%ROOT%\captures" mkdir "%ROOT%\captures"
start "" explorer "%ROOT%\captures"
exit /b 0

:do_tests
call :isrunning
if "%BOTRUN%"=="1" (
  echo A bot is running; tests do not touch the game but will slow things down.
)
echo The full test suite takes about 7 minutes.
choice /c YN /m "Run it now"
if errorlevel 2 exit /b 0
wsl -d %DISTRO% -u root --cd "%ROOT%" -- /opt/ygvenv/bin/python -m pytest -q -p no:cacheprovider
echo pytest exit code: %ERRORLEVEL%
exit /b 0

:do_emu
echo --- ldconsole list2 ---
if exist "%LDCON%" ("%LDCON%" list2) else (echo ldconsole.exe not found at %LDCON%)
echo.
echo --- ldconsole isrunning (index 0) ---
if exist "%LDCON%" ("%LDCON%" isrunning --index 0) else (echo skipped)
echo.
echo --- adb devices ---
if exist "%ADB%" ("%ADB%" devices) else (echo adb.exe not found at %ADB%)
echo.
echo If the emulator is not running, start LDPlayer yourself, wait for the home screen, then re-check.
exit /b 0

:report_running
echo BOTRUN=%BOTRUN% (0=no 1=yes 2=WSL error)
exit /b 0
