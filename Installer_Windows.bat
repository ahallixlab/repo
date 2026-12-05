@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo === Installation de DeepTradeSim ===
REM L'environnement Python est cree HORS du projet (chemin court) : evite l'erreur Windows 206 "nom de fichier trop long".
set "VENV=%LOCALAPPDATA%\DeepTradeSim\venv"
where python >nul 2>nul || (echo Python 3.10+ est requis : https://www.python.org/downloads/ ^(cochez "Add Python to PATH"^) & pause & exit /b 1)
if not exist "%VENV%\Scripts\python.exe" ( python -m venv "%VENV%" || (echo Echec creation environnement & pause & exit /b 1) )
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install -r requirements-dashboard.txt || (echo Echec installation des dependances & pause & exit /b 1)
if exist installer\make_shortcut.ps1 (
  echo Creation du raccourci sur le Bureau...
  powershell -NoProfile -ExecutionPolicy Bypass -File installer\make_shortcut.ps1 -Root "%~dp0"
)
echo.
echo Installation terminee. Environnement : %VENV%
echo Lancez le dashboard avec DeepTradeSim.bat (ou B_LANCER_DASHBOARD_Windows.bat).
pause
