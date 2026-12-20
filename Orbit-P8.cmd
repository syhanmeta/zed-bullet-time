@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "runtime\core\python.exe" (
 echo Extract Orbit-P8-01-Core.zip first. Do not run inside a ZIP.
 pause
 exit /b 1
)
"runtime\core\python.exe" -B setup\p8_run.py %*
if errorlevel 1 (
 echo Check the message above and P8-START.md.
 pause
 exit /b 1
)
