@echo off
rem Optional local engines inside the ReelForge venv: Kokoro (ONNX), Piper, faster-whisper.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Run start.bat once first. & pause & exit /b 1 )
".venv\Scripts\python.exe" -m pip install -r requirements-optional.txt
pause
