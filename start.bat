@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\start-production.ps1"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
