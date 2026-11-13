@echo off
rem Install every library ReelForge can use (see scripts\install_all.py for options, e.g. --gpu, --comfyui DIR).
setlocal
cd /d "%~dp0"
set "PYCMD="
py -3.12 -c "import sys" >nul 2>&1 && set "PYCMD=py -3.12"
if not defined PYCMD py -3.11 -c "import sys" >nul 2>&1 && set "PYCMD=py -3.11"
if not defined PYCMD py -3.13 -c "import sys" >nul 2>&1 && set "PYCMD=py -3.13"
if not defined PYCMD python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PYCMD=python"
if not defined PYCMD (
  echo Python 3.11+ was not found. Install Python 3.12 from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^).
  pause
  exit /b 1
)
%PYCMD% scripts\install_all.py %*
pause
