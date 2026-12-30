@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "TEMP=%~dp0.server-tmp"
set "TMP=%TEMP%"
if not exist "%TEMP%" mkdir "%TEMP%"
set "PYTHON=%~dp0.venv-cockpit\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" -B -c "import sys; sys.exit(sys.version_info[:2] < (3, 9))" >nul 2>&1
if not errorlevel 1 goto probe
for /f "delims=" %%P in ('py -3 -B -c "import sys; print(sys.executable)" 2^>nul') do set "PYTHON=%%P"
"%PYTHON%" -B -c "import sys; sys.exit(sys.version_info[:2] < (3, 9))" >nul 2>&1
if not errorlevel 1 goto probe
echo Install 64-bit Python 3.10 or newer and add it to PATH.
goto failed
:probe
"%PYTHON%" -B -c "import can; from can.interfaces.vector import VectorBus" >nul 2>&1
if not errorlevel 1 goto run
set "VECTOR_ENV=%TEMP%\vector-env"
if exist "%VECTOR_ENV%\Scripts\python.exe" goto check
echo Creating a local Python environment for the cockpit collector...
"%PYTHON%" -B -m venv "%VECTOR_ENV%"
if errorlevel 1 goto failed
:check
set "PYTHON=%VECTOR_ENV%\Scripts\python.exe"
"%PYTHON%" -B -c "import can; from can.interfaces.vector import VectorBus" >nul 2>&1
if not errorlevel 1 goto run
"%PYTHON%" -B -m pip --disable-pip-version-check install --no-cache-dir python-can==4.6.1
if errorlevel 1 goto failed
:run
"%PYTHON%" -B -X utf8 cockpit_vector_monitor.py %*
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
