@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.11 or newer and enable "Add Python to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the project virtual environment...
  python -m venv .venv
  if errorlevel 1 (
    echo Could not create the virtual environment. Check your Python installation.
    pause
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"
echo Checking project dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed. See the error above and check your internet connection.
  pause
  exit /b 1
)

echo Starting Smart Parking. Open http://127.0.0.1:5000 in your browser.
python app.py
echo The server has stopped.
pause
