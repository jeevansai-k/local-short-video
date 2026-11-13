@echo off
rem Rebuild the web UI (only needed if you change frontend\src). Requires Node.js 20+.
cd /d "%~dp0..\frontend"
call npm ci || call npm install
call npm run build
echo UI built into frontend\dist
