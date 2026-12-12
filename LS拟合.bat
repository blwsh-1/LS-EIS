@echo off
rem LS-only EIS fit panel (portable, sidecar runtime)
setlocal
set "HERE=%~dp0"
if not exist "%HERE%runtime\pythonw.exe" (
  echo [LS-fit] missing runtime\pythonw.exe
  pause
  exit /b 1
)
set "BMDRT_FIT_HOME=%HERE%data"
start "" "%HERE%runtime\pythonw.exe" "%HERE%app\launcher.py" %*
exit /b 0
