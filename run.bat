@echo off
title Researcher bot
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install it from https://www.python.org/downloads/
  pause
  exit /b 1
)

echo Installing requirements...
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Could not install the requirements. Check your internet connection.
  pause
  exit /b 1
)

echo.
echo  Researcher panel starting...
echo  Open http://127.0.0.1:5000 in your browser
echo.
python app.py
pause
