@echo off
rem ReelForge launcher for Windows: creates .venv on first run, installs
rem dependencies when requirements.txt changes, then starts the server.
setlocal
cd /d "%~dp0"
title ReelForge
set PYTHONUTF8=1

set "PYCMD="
py -3.12 -c "import sys" >nul 2>&1 && set "PYCMD=py -3.12"
if not defined PYCMD py -3.11 -c "import sys" >nul 2>&1 && set "PYCMD=py -3.11"
if not defined PYCMD py -3.13 -c "import sys" >nul 2>&1 && set "PYCMD=py -3.13"
if not defined PYCMD python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PYCMD=python"
if not defined PYCMD (
  echo Python 3.11 or newer was not found.
  echo Install Python 3.12 from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment in .venv ...
  %PYCMD% -m venv .venv
  if errorlevel 1 ( echo Could not create the virtual environment. & pause & exit /b 1 )
)
call ".venv\Scripts\activate.bat"

fc /b requirements.txt .venv\rf_requirements.txt >nul 2>&1
if errorlevel 1 (
  echo Installing dependencies ...
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
  if errorlevel 1 ( echo Dependency installation failed. & pause & exit /b 1 )
  copy /y requirements.txt .venv\rf_requirements.txt >nul
)

if not exist ".env" copy ".env.example" ".env" >nul

where ffmpeg >nul 2>&1
if errorlevel 1 (
  echo.
  echo  WARNING: FFmpeg was not found. Install it with:   winget install Gyan.FFmpeg
  echo  then close and reopen this window ^(or set RF_FFMPEG_PATH in .env^).
  echo.
)

python -m reelforge %*
if errorlevel 1 pause
