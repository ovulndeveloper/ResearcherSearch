@echo off
title Researcher bot
cd /d "%~dp0"
python -m pip install -r requirements.txt >nul 2>&1
echo.
echo  Researcher panel starting...
echo  Open http://127.0.0.1:5000 in your browser
echo.
python app.py
pause
