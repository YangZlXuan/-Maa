"""在指定 MuMu 实例中重启游戏，只登录本机已绑定的角色。"""

import subprocess
from time import monotonic

from winrt.windows.globalization import Language
from winrt.windows.media.ocr import OcrEngine

import check_mumu as mumu
import role_vision
from claim_rewards import button, check_stop, on_map, tap


def launch(cancel):
    # MuMu 在 -S 结束游戏后无法只凭包名解析入口，使用游戏注册的桌面启动组件。
    package = mumu.foreground()
    if package != mumu.GAME_PACKAGE and not (package == mumu.MUMU_DESKTOP and mumu.game_exited()):
        raise SystemExit("安卓前台已切换或游戏仍在后台，未重启游戏。")
    check_stop(cancel)
    try:
        result = subprocess.run(
            [mumu.ADB, "-s", mumu.DEVICE, "shell", "am", "start", "-S",
             "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
             "-n", f"{mumu.GAME_PACKAGE}/com.leiting.sdk.activity.PrivacyActivity"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ConnectionError(f"无法在 MuMu 中启动《杖剑传说》。{exc}") from exc
    output = (result.stdout + result.stderr).strip()
    if result.returncode or "Error" in output or "Exception" in output:
        raise ConnectionError(f"《杖剑传说》启动失败。{output}")


def restart(role, cancel, progress):
    engine = OcrEngine.try_create_from_language(Language("zh-Hans"))
    if engine is None:
        raise SystemExit("缺少 Windows 中文 OCR，无法核对绑定角色，未重启游戏。")
    check_stop(cancel)
    tasker = mumu.connect()
    launch(cancel)
    progress("已发出游戏重启指令，等待公告或登录界面。")
    login(tasker, engine, role, cancel, progress)
    return tasker


def login(tasker, engine, role, cancel, progress):
    # 仅服务器按钮允许补点一次，选择角色和进入游戏都只点击一次。
    stage = "登录界面"
    deadline = monotonic() + 180
    dismissed = False
    ready_since = None
    reopen_at = None
    while monotonic() < deadline:
        check_stop(cancel, 0.4)
        frame = mumu.capture(tasker.controller, launching=(stage == "登录界面"))
        if frame is None:
            ready_since = None
            continue
        if stage == "进入游戏":
            if not (mumu.recognize(tasker, frame, "home").hit or on_map(tasker, frame)):
                ready_since = None
                continue
            # 家园按钮可先于昵称出现。等界面稳定后才做一次昵称核对。
            if ready_since is None:
                ready_since = monotonic()
            if monotonic() - ready_since < 3:
                continue
            if role_vision.player_name(engine, frame) != role["name"]:
                raise SystemExit("进入游戏后无法核对绑定角色，已停止自动操作。")
            progress("已进入游戏并核对绑定角色。")
            return

        if stage in ("登录界面", "角色列表") and mumu.recognize(
            tasker, frame, "login_roles", (185, 95, 170, 74)
        ).hit:
            ready_since = None
            if not mumu.recognize(tasker, frame, "login_tab", (55, 158, 175, 60)).hit:
                continue
            progress("已打开角色列表，正在核对绑定位面和昵称。")
            row = role_vision.find_role(engine, frame, role)
            # 等选角后的登录页稳定，再核对动态背景上的服务器名。
            tap(tasker, row, cancel, delay=2)
            stage = "核对服务器"
            progress("已选择绑定角色，正在核对登录页服务器。")
            continue

        if stage == "登录界面" and mumu.recognize(tasker, frame, "login_notice", (203, 34, 140, 73)).hit:
            ready_since = None
            if not dismissed:
                tap(tasker, button(tasker, frame, "back"), cancel, delay=0.7)
                dismissed = True
                progress("已关闭公告，等待登录界面。")
            continue
        if stage == "角色列表" and (reopen_at is None or monotonic() < reopen_at):
            continue
        servers = mumu.recognize(tasker, frame, "login_servers", (455, 12, 81, 83)).box
        # 呼吸动画最暗时实测约 0.53，限于按钮文字位置并与服务器图标共同识别。
        enter = servers and mumu.recognize(tasker, frame, "login_enter", (159, 771, 222, 47), threshold=0.5).box
        if not enter:
            ready_since = None
            continue
        if stage == "登录界面":
            if ready_since is None:
                ready_since = monotonic()
            if monotonic() - ready_since < 1:
                continue
            reopen_at = monotonic() + 3
            tap(tasker, servers, cancel, delay=0.8)
            stage = "角色列表"
            progress("已点击服务器，等待角色列表。")
        elif stage == "角色列表":
            reopen_at = None
            tap(tasker, servers, cancel, delay=0.8)
            progress("点击服务器 3 秒后仍在登录页，已补点一次服务器。")
        else:
            if role_vision.login_server(engine, frame, role["server"]) != role["server"]:
                raise SystemExit("登录页服务器与绑定不符或无法识别，未进入游戏。")
            tap(tasker, enter, cancel, delay=0.8)
            ready_since = None
            stage = "进入游戏"
            progress("服务器核对通过，等待进入游戏。")
    raise SystemExit(f"游戏重启超时，停在“{stage}”步骤，请检查当前画面。")
