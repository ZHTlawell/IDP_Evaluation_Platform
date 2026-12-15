@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\repair.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo Repair failed. Inspect logs and current running tasks.
if "%RC%"=="0" echo Dependency repair completed.
pause
exit /b %RC%
