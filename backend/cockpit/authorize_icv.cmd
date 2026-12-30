@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=E:\ChatGPT\ZL\cockpit-baseline-admin\.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" -B -X utf8 manage_baseline_access.py
pause
