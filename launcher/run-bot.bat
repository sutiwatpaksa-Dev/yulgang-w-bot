@echo off
rem Runs INSIDE the 'Yulgang Bot' window (started by Bot-Menu.bat). Do not double-click normally.
title Yulgang Bot
set "WSL_UTF8=1"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
echo ============================================================
echo  Yulgang Bot  (close this window or press Ctrl+C to stop)
echo  Safe stop: use Stop-Bot.bat or menu option 2
echo ============================================================
wsl -d Ubuntu-24.04 -u root --cd "%ROOT%" -- env PYTHONPATH=. /opt/ygvenv/bin/python -m bot --config config/bot.quest2.local.yaml --log-dir logs --capture-dir captures --stop-file launcher/.stop
set "RC=%ERRORLEVEL%"
echo.
echo Bot exited with code %RC%   (0=stopped, 1=halt/needs attention, 2=driver failure, 3=bad config)
echo See logs\alerts.log for the reason.
pause
