@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0scripts\setup.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo Installation failed. Review the error above.
if "%RC%"=="0" echo Installation completed. Review local configuration before starting.
pause
exit /b %RC%
