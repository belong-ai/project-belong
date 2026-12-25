@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating local virtual environment...
  py -3 -m venv .venv
  if errorlevel 1 (
    echo Failed to create venv. Make sure Python is installed and available as py -3.
    pause
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"

python -m pip install --upgrade pip >nul
if exist "requirements.txt" (
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Failed to install requirements.
    pause
    exit /b 1
  )
)

set BELONG_OPEN_BROWSER=1
set BELONG_PORT=8790
python belong_app.py

pause
