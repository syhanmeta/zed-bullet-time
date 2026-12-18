@echo off
setlocal
cd /d "%~dp0"
set "BT_PY=python"
if exist "%USERPROFILE%\venvs\zed-bt\Scripts\python.exe" set "BT_PY=%USERPROFILE%\venvs\zed-bt\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "BT_PY=%CD%\.venv\Scripts\python.exe"
if exist ".deps" if "%BT_PY%"=="python" set "PYTHONPATH=%CD%\.deps;%PYTHONPATH%"
"%BT_PY%" -m bt control
if errorlevel 1 pause
