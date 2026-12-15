@echo off
cd /d "%~dp0"
curl.exe --noproxy "*" --silent --fail --max-time 3 http://127.0.0.1:17634/api/instances >nul
if not errorlevel 1 (
    start "" http://127.0.0.1:17634/
    exit /b 0
)
chcp 65001 >nul
where.exe /q uv.exe
if errorlevel 1 (
    echo 未找到 uv，请在 PowerShell 中运行以下命令安装。
    echo     winget install --id=astral-sh.uv -e
    echo 安装后请关闭此窗口，重新双击启动文件。若已安装，请检查 PATH 环境变量。
    pause
    exit /b 1
)
uv run multi.py
if errorlevel 1 pause
