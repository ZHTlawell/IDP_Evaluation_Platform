@echo off
setlocal
choice /M "Stop production services and restart? Pause active tasks first"
if errorlevel 2 exit /b 1
powershell.exe -NoProfile -File "%~dp0scripts\stop.ps1" -Production
if errorlevel 1 exit /b 1
powershell.exe -NoProfile -File "%~dp0scripts\start-production.ps1"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
