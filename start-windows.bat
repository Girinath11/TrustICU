@echo off
rem One-click TrustICU demo for Windows. Needs only Python 3.11 or newer (python.org).
rem First run: installs packages and builds the demo (about 10 minutes). Later runs start in seconds.
setlocal
cd /d "%~dp0backend"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.11+ from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup, then run this file again.
  pause
  exit /b 1
)

if not exist .venv\Scripts\python.exe (
  echo [1/4] Creating a Python environment...
  python -m venv .venv || goto :fail
)
rem Call the environment's python directly so the folder can be moved or renamed later.
set "PY=%CD%\.venv\Scripts\python.exe"
"%PY%" -c "import sys" >nul 2>nul || (
  echo The Python environment is broken, rebuilding it...
  rmdir /s /q .venv
  python -m venv .venv || goto :fail
)

if exist .venv\installed.txt "%PY%" -c "import fastapi, sqlalchemy" >nul 2>nul || del .venv\installed.txt 2>nul
if not exist .venv\installed.txt (
  echo [2/4] Installing packages, this takes a few minutes...
  "%PY%" -m pip install --upgrade pip >nul
  "%PY%" -m pip install -r requirements.txt || goto :fail
  echo ok> .venv\installed.txt
)

if not exist data\physionet2012\icustays.csv (
  echo [3/4] Downloading the PhysioNet 2012 ICU data, about 20 MB...
  "%PY%" -m ml.download_physionet2012 || goto :fail
)

if not exist data\physionet2012\icustays.csv (
  echo [3/4] Unpacking 12,000 ICU patients, about 4 minutes...
  "%PY%" -m ml.convert_physionet2012 || goto :fail
)

echo [4/4] Preparing the 10 demo hospitals (first run only)...
"%PY%" -m app.seed_if_empty || goto :fail

echo.
echo Starting TrustICU. Keep this window open; close it to stop.
echo Dashboard: http://localhost:8000   Password for every demo account: trusticu-demo
echo Encryption key: backend\keys\master.key  (back it up; without it the patient names cannot be read)
start "TrustICU monitors" /min cmd /c ".venv\Scripts\python.exe -m simulator.run --api http://localhost:8000"
start "" http://localhost:8000
"%PY%" -m uvicorn app.main:app --port 8000
goto :eof

:fail
echo.
echo Something went wrong above. Copy the error and send it to Claude.
pause
exit /b 1
