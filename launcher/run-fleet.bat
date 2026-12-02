@echo off
rem Runs INSIDE the 'Yulgang Fleet' window (started by Fleet-Menu.bat). Do not double-click normally.
title Yulgang Fleet
set "WSL_UTF8=1"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
echo ============================================================
echo  Yulgang Fleet  (close this window or press Ctrl+C to stop)
echo  Safe stop: Fleet-Menu.bat option 4
echo ============================================================
wsl -d Ubuntu-24.04 -u root --cd "%ROOT%" -- env PYTHONPATH=. /opt/ygvenv/bin/python -m bot.fleet run
set "RC=%ERRORLEVEL%"
echo.
echo Fleet exited with code %RC%   (0=ok, 1=error or abort, 3=bad config)
echo See runtime\fleet\alerts.log and each runtime\fleet\N\logs\alerts.log for reasons.
pause
