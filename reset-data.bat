@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\reset-data.ps1" %*
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
