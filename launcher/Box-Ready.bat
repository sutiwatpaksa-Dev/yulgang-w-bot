@echo off
setlocal EnableExtensions
rem Box-Ready.bat - READ-ONLY readiness report before a box-phone run (tools\box_ready.py).
rem Checks the code against origin/main, the control config, every registered phone / emulator, and a
rem running panel. Sends no tap and changes nothing. Extra arguments go to box_ready.py (--no-fetch, --config FILE).
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "WSL_UTF8=1"
cd /d "%ROOT%"

where wsl >nul 2>nul
if not errorlevel 1 (
  wsl -d Ubuntu-24.04 -u root --cd "%ROOT%" -- test -x /opt/ygvenv/bin/python >nul 2>nul
  if not errorlevel 1 (
    wsl -d Ubuntu-24.04 -u root --cd "%ROOT%" -- env PYTHONPATH=. /opt/ygvenv/bin/python tools/box_ready.py %*
    goto :done
  )
)
if exist "%ROOT%\.venv\Scripts\python.exe" (
  "%ROOT%\.venv\Scripts\python.exe" tools\box_ready.py %*
  goto :done
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 tools\box_ready.py %*
  goto :done
)
python tools\box_ready.py %*
:done
set "RC=%ERRORLEVEL%"
echo.
echo exit code %RC%   (0 = ready, 1 = ready with warnings, 2 = not ready)
pause
endlocal & exit /b %RC%
