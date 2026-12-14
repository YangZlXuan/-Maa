@echo off
cd /d "%~dp0"
curl.exe --noproxy "*" --silent --fail --max-time 3 http://127.0.0.1:17634/api/instances >nul
if not errorlevel 1 (
    start "" http://127.0.0.1:17634/
    exit /b 0
)
uv run multi.py
if errorlevel 1 pause
