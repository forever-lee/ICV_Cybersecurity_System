@echo off
setlocal
rem Optional first argument overrides CLOUD_HTTP_URL from canoe_attack_agent.py.
if not "%~1"=="" set "CLOUD_HTTP_URL=%~1"
python "%~dp0canoe_attack_agent.py"
if errorlevel 1 pause
