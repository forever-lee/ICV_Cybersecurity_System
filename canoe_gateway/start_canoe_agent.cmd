@echo off
setlocal
if not "%~1"=="" (
    set "CLOUD_HTTP_URL=%~1"
) else if not defined CLOUD_HTTP_URL (
    set "CLOUD_HTTP_URL=http://127.0.0.1:8001"
)
if not defined VEHICLE_ID set "VEHICLE_ID=VHC-001"
if not defined VEHICLE_INGEST_TOKEN (
    echo Please set VEHICLE_INGEST_TOKEN to the cloud ingest token before starting the agent.
    pause
    exit /b 2
)
set "CANOE_CONFIG_PATH=%~dp0canoe_attack.cfg"
python "%~dp0canoe_attack_agent.py"
if errorlevel 1 pause
