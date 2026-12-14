@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\health-check.ps1"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
