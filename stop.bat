@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\stop.ps1" -Production
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
