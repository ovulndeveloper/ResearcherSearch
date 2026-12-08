@echo off
title Researcher bot
cd /d "%~dp0"

rem --- find Python -----------------------------------------------------------
set PY=
where python >nul 2>nul && set PY=python
if "%PY%"=="" (
  where py >nul 2>nul && set PY=py
)
if "%PY%"=="" (
  echo Python was not found. Install it from https://www.python.org/downloads/
  pause
  exit /b 1
)

rem --- private environment (keeps your system Python clean) -------------------
if not exist ".venv\Scripts\python.exe" (
  echo Creating local environment...
  %PY% -m venv .venv
)

set VPY=.venv\Scripts\python.exe
if not exist "%VPY%" set VPY=%PY%

rem --- install requirements only when something is missing -------------------
"%VPY%" -c "import flask, requests, bs4, tldextract, langdetect, ddgs, lxml, charset_normalizer, socks" >nul 2>nul
if errorlevel 1 (
  echo Installing requirements...
  "%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt
  if errorlevel 1 (
    echo.
    echo Could not install the requirements. Check your internet connection.
    pause
    exit /b 1
  )
)

echo.
echo  Researcher panel starting...
echo  http://127.0.0.1:5000
echo.
start "" cmd /c "timeout /t 2 >nul & start http://127.0.0.1:5000"
"%VPY%" app.py
pause
