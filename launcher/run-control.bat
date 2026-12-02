@echo off
rem Runs INSIDE the 'Yulgang Control' window (started by Control-Panel.bat). Do not double-click normally.
title Yulgang Control
set "WSL_UTF8=1"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
echo ============================================================
echo  Yulgang Control Panel  http://127.0.0.1:8765/
echo  Closing this window or pressing Ctrl+C STOPS every bot safely.
echo  Closing only the browser tab stops nothing.
echo ============================================================
wsl -d Ubuntu-24.04 -u root --cd "%ROOT%" -- env PYTHONPATH=. /opt/ygvenv/bin/python -m bot.control serve
set "RC=%ERRORLEVEL%"
echo.
echo Control panel exited with code %RC%   (0=ok, 1=refused: another panel/fleet running or port busy, 3=bad config)
echo See configs\control.example.yaml and docs\control.md
pause
