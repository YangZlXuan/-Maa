@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if "%~1"=="--after-update" goto check_uv
curl.exe --noproxy "*" --silent --fail --max-time 2 http://127.0.0.1:17635/api/status >nul
if not errorlevel 1 (
    start "" http://127.0.0.1:17635/
    exit /b 0
)
chcp 65001 >nul
if not exist "..\.git" (
    echo 当前目录不是 Git 仓库，跳过自动更新。
    goto check_uv
)
where.exe /q git.exe || (
    echo 未找到 Git，跳过自动更新。
    goto check_uv
)
curl.exe --noproxy "*" --silent --fail --max-time 3 http://127.0.0.1:17634/ >nul
if not errorlevel 1 (
    echo 多开助手正在运行，跳过自动更新。
    goto check_uv
)
set "on_main="
for /f "delims=" %%B in ('git.exe -C .. branch --show-current') do if "%%B"=="main" set "on_main=1"
if not defined on_main (
    echo 未确认当前分支为 main，跳过自动更新。
    goto check_uv
)
rem 包括暂存区和未跟踪文件。检查失败时也保留本地版本。
for /f "delims=" %%S in ('git.exe -C .. status --porcelain -unormal ^|^| echo ERROR') do (
    echo 本地有未提交的改动或无法读取仓库状态，跳过自动更新。
    goto check_uv
)
echo 正在检查 origin/main 的更新…
set "GIT_TERMINAL_PROMPT=0"
git.exe -C .. -c credential.interactive=false -c http.lowSpeedLimit=1 -c http.lowSpeedTime=10 fetch --quiet --no-tags origin refs/heads/main:refs/remotes/origin/main
if errorlevel 1 (
    echo 获取更新失败，请检查网络和仓库权限。继续启动本地版本。
    goto check_uv
)
rem 更新可能替换本脚本，整块读取后重新从文件开头执行，避免按旧位置续读。
(
    git.exe -C .. merge --ff-only --no-autostash --no-overwrite-ignore refs/remotes/origin/main
    if errorlevel 1 (
        echo 无法快进更新，请检查上方 Git 提示。继续启动本地版本。
        goto check_uv
    )
    "%~nx0" --after-update
)

:check_uv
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
