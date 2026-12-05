@echo off
REM DeepTradeSim - mise a jour quotidienne (lance par le Planificateur de taches ou a la main).
REM Prerequis : cles privees v2 dans keys\ (ou variables DTS_KEY_*), et "pip install yfinance" pour --fetch.
REM Journal : outputs\daily_live\scheduler.log   |   Rapport : outputs\daily_live\last_update_report.json
cd /d "%~dp0.."
if not exist outputs\daily_live mkdir outputs\daily_live
set PY=python
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
if exist "%LOCALAPPDATA%\DeepTradeSim\venv\Scripts\python.exe" set PY="%LOCALAPPDATA%\DeepTradeSim\venv\Scripts\python.exe"
echo ===== %DATE% %TIME% ===== >> outputs\daily_live\scheduler.log
%PY% scripts\run_daily_update.py --fetch --refresh-offline >> outputs\daily_live\scheduler.log 2>&1
set RC=%ERRORLEVEL%
echo code de sortie : %RC% >> outputs\daily_live\scheduler.log
exit /b %RC%
