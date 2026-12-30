@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=E:\ChatGPT\ZL\cockpit-baseline-admin\.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" -B -X utf8 run_baseline_api.py --check
if errorlevel 1 (
    echo Start start_baseline_api.cmd first and check port 8766.
    pause
    exit /b 1
)
echo Use the existing cpolar client. Create or start the HTTP tunnel below.
echo Name: cockpit-readonly    Local port: 8766
echo Copy the HTTPS address from the online tunnel list. Do not share port 8765.
start "" "http://127.0.0.1:9200/"
pause
