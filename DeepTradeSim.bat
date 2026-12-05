@echo off
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\DeepTradeSim\venv"
if exist "%VENV%\Scripts\python.exe" (
  set "PY=%VENV%\Scripts\python.exe"
) else if exist .venv\Scripts\python.exe (
  set "PY=.venv\Scripts\python.exe"
) else (
  echo Lancez d'abord Installer_Windows.bat ^(ou A_INSTALLER_Windows.bat^)
  pause
  exit /b 1
)
"%PY%" launcher.py
