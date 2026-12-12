@echo off
rem LS-only EIS fit panel - console mode for troubleshooting
setlocal
set "HERE=%~dp0"
set "BMDRT_FIT_HOME=%HERE%data"
"%HERE%runtime\python.exe" "%HERE%app\launcher.py" %*
echo.
echo [LS-fit] exited with code %errorlevel%
pause
