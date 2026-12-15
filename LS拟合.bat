@echo off
rem LS-only EIS fit panel (portable + installed)
setlocal
set "HERE=%~dp0"
if not exist "%HERE%runtime\pythonw.exe" (
  echo [LS-fit] missing runtime\pythonw.exe
  pause
  exit /b 1
)
rem Installed build (installed.flag) keeps data in %LOCALAPPDATA%\ls_fit via
rem launcher.py; portable build stores data in this folder's data\
if not exist "%HERE%installed.flag" set "BMDRT_FIT_HOME=%HERE%data"
start "" "%HERE%runtime\pythonw.exe" "%HERE%app\launcher.py" %*
exit /b 0
