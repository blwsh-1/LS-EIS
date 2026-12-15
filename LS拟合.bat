@echo off
rem LS-only EIS fit panel (portable + installed)
setlocal
set "HERE=%~dp0"
if not exist "%HERE%runtime\pythonw.exe" (
  echo [LS-fit] missing runtime\pythonw.exe
  pause
  exit /b 1
)
rem Data (workspace, results snapshots, figures, logs) stays in this folder's
rem data\ for both portable and installed builds - never %LOCALAPPDATA%.
set "BMDRT_FIT_HOME=%HERE%data"
start "" "%HERE%runtime\pythonw.exe" "%HERE%app\launcher.py" %*
exit /b 0
