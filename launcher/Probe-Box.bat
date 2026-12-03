@echo off
setlocal
rem Probe-Box.bat - READ-ONLY probe of the phones in the box (see docs\box-runbook.md).
rem It sends no taps and changes nothing on any phone. Extra arguments are passed to box_probe.py,
rem for example:  Probe-Box.bat --limit 3     or     Probe-Box.bat --serial SERIAL1 SERIAL2
cd /d "%~dp0.."

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython

rem adb: use %ADB% if set, else adb on PATH, else ask for the path of adb.exe
if defined ADB goto :haveadb
where adb >nul 2>nul
if not errorlevel 1 (
  set "ADB=adb"
  goto :haveadb
)
echo adb was not found on PATH.
set /p "ADB=Type the full path of adb.exe (for example D:\platform-tools\adb.exe): "
:haveadb
set "ADB=%ADB:"=%"
if "%ADB%"=="" goto :noadb

echo Using adb: %ADB%
echo Running the read-only probe. This can take a few minutes for many phones.
%PY% tools\box_probe.py --adb "%ADB%" %*
set "RC=%ERRORLEVEL%"
echo.
if exist runtime\probe start "" explorer runtime\probe
echo Send back the newest box-probe-*.txt and box-probe-*.json files (not screenshots, not accounts).
echo Exit code: %RC%
pause
exit /b %RC%

:nopython
echo Python was not found. Get Python 3 from python.org (tick "Add python to PATH"), then run this again.
pause
exit /b 1

:noadb
echo No adb path given. Nothing was run.
pause
exit /b 1
