@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\update.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo Update not complete; do not retry blindly, inspect backup and state.
if "%RC%"=="0" echo Update completed. Run health_check.bat after starting.
pause
exit /b %RC%
