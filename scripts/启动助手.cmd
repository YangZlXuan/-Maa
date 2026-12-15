@echo off
setlocal
cd /d "%~dp0"
curl.exe --noproxy "*" --silent --fail --max-time 2 http://127.0.0.1:17635/api/status >nul
if not errorlevel 1 (
    start "" http://127.0.0.1:17635/
    exit /b 0
)
chcp 65001 >nul
set "PATH=%PATH%;%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Microsoft\WinGet\Links"
where.exe /q uv.exe && goto launch

where.exe /q winget.exe || (
    echo 未找到 uv 和 WinGet。请先安装 Windows 应用安装程序或手动安装 uv。
    goto install_failed
)
echo 未找到 uv，正在通过 WinGet 为当前用户安装，请保持联网。
winget.exe install --id astral-sh.uv --exact --source winget --scope user --no-upgrade
if not "%errorlevel%"=="0" (
    echo WinGet 安装 uv 失败，请查看上方错误信息。
    goto install_failed
)

rem WinGet 可能将实际安装目录写入用户 PATH，当前窗口需要重新读取。
for /f "delims=" %%P in ('powershell.exe -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','User')"') do set "PATH=%PATH%;%%P"
where.exe /q uv.exe || (
    echo WinGet 已完成安装，但未找到 uv.exe。请检查用户 PATH 后重新启动助手。
    goto install_failed
)

:launch
uv.exe run app.py
if "%errorlevel%"=="0" exit /b 0
goto failed

:install_failed
echo uv 安装说明 https://docs.astral.sh/uv/getting-started/installation/
:failed
pause
exit /b 1
