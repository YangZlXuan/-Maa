@echo off
cd /d "%~dp0"
curl.exe --noproxy "*" --silent --fail --max-time 2 http://127.0.0.1:17635/api/status >nul
if not errorlevel 1 (
    start "" http://127.0.0.1:17635/
    exit /b 0
)
uv run app.py
if errorlevel 1 pause
