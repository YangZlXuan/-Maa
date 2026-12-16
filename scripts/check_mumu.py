# /// script
# requires-python = ">=3.10"
# dependencies = ["MaaFw==6.0.0"]
# ///
"""在《杖剑传说》家园时，从项目根目录运行 uv run scripts/check_mumu.py。加 --click 可打开日常任务再返回。"""

import argparse
import re
import socket
import subprocess
import time
from contextlib import contextmanager, nullcontext

from maa.controller import AdbController
from maa.define import LoggingLevelEnum, MaaAdbInputMethodEnum, MaaAdbScreencapMethodEnum
from maa.pipeline import JTemplateMatch
from maa.resource import Resource
from maa.tasker import Tasker

from mumu_instances import discover, find_adb
from project_paths import RESOURCE


ADB = None
DEVICE = ""
DEFAULT_ADDRESS = ("127.0.0.1", 17635)
GAME_PACKAGE = "com.leiting.zjcs"
MUMU_DESKTOP = "app.lawnchair"
_recover_frame = None
_paused = 0.0


class GameClosed(ConnectionError):
    """游戏进程已退出，模拟器回到桌面。"""


def primary_device():
    """单开和命令行共用 0 号实例，不能误选其他正在运行的角色。"""
    global ADB
    try:
        ADB = find_adb()
        for item in discover(ADB):
            if item["index"] == 0:
                return item["device"]
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    raise SystemExit("未发现可连接的 MuMu 0 号实例。请启动 0 号实例并开启本地 ADB，或用多开助手选择其他实例。")


@contextmanager
def single_input():
    """会点击游戏的旧命令行入口也占用单开端口，防止与助手同时操作 0 号。"""
    with socket.socket() as sock:
        try:
            sock.bind(DEFAULT_ADDRESS)
        except OSError as exc:
            raise SystemExit("0 号控制端口已占用，请在现有助手中操作。") from exc
        yield

# 模板和识别区域统一使用 540×960 竖屏坐标。范围为左上角坐标和宽高。
REGIONS = {
    "home": (215, 855, 105, 105),
    "menu": (456, 726, 84, 56),
    "tasks": (25, 469, 245, 111),
    "back": (0, 866, 120, 94),
    "daily": (0, 0, 184, 78),
    "claim": (350, 84, 163, 781),
    "go": (350, 84, 163, 781),
}


def foreground():
    # MuMu 导出完整窗口列表时曾触发 system_server 崩溃，只读输入服务的主屏焦点。
    try:
        focus = subprocess.check_output(
            [ADB, "-s", DEVICE, "shell", "dumpsys input | grep -A 1 'FocusedWindows:'"],
            encoding="utf-8", timeout=5,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise ConnectionError(f"ADB 无法读取 {DEVICE} 前台状态。") from exc
    if f"Application Not Responding: {GAME_PACKAGE}" in focus:
        raise SystemExit("安卓提示《杖剑传说》无响应，已停止，请检查游戏进程。")
    package = re.search(r"displayId=0, name='[^'\n]*? ([\w.]+)/", focus)
    return package.group(1) if package else None


def game_exited():
    # 手动切到桌面但游戏还在后台时，不抢回前台。
    try:
        result = subprocess.run([ADB, "-s", DEVICE, "shell", "pidof", GAME_PACKAGE],
                                capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ConnectionError("无法检查 MuMu 中的游戏进程。") from exc
    return result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip()


@contextmanager
def recover_reads(handler):
    """每个模拟器进程只串行执行一个任务，离开任务后恢复普通截图。"""
    global _recover_frame, _paused
    _recover_frame = handler
    try:
        yield
    finally:
        _recover_frame = None
        _paused = 0.0


def task_time():
    """识别和操作计时扣除断线时间，控制台用时和采集时间仍取真实时间。"""
    return time.monotonic() - _paused


def capture(controller, *, launching=False):
    global _paused
    if launching or _recover_frame is None:
        return read_frame(controller, launching=launching)
    # 前台查询本身也可能超时，从第一次读取前开始计时。
    started = time.monotonic()
    try:
        return read_frame(controller)
    except GameClosed:
        raise
    except ConnectionError as exc:
        frame = _recover_frame(controller, exc)
        _paused += time.monotonic() - started
        return frame


def read_frame(controller, *, launching=False):
    package = foreground()
    if launching and package in (MUMU_DESKTOP, None):
        return None  # 冷启动过程中，安卓窗口可能短暂为空。
    if package == MUMU_DESKTOP and game_exited():
        raise GameClosed("《杖剑传说》已退出，MuMu 已回到桌面。")
    if package != GAME_PACKAGE:
        raise SystemExit("当前安卓前台应用不是《杖剑传说》，已停止。")
    job = controller.post_screencap().wait()
    if not job.succeeded:
        raise ConnectionError("MuMu 截图失败，请检查本地 ADB 连接。")
    frame = job.get()
    if frame is None:
        raise ConnectionError("MuMu 未返回截图。")
    # 首次截图后才能取得实际尺寸，不能仅凭缩放后的宽高放行其他设备。
    width, height = controller.resolution
    if (width, height) not in ((540, 960), (720, 1280)):
        raise SystemExit(f"游戏画面为 {width}×{height}，请使用 540×960 或 720×1280 竖屏。")
    if frame.shape[:2] != (960, 540):
        raise SystemExit("截图未正确缩放至 540×960，已停止操作。")
    return frame


def recognize(tasker, frame, name, roi=None, threshold=0.93):
    params = JTemplateMatch(template=[f"{name}.png"], roi=roi or REGIONS[name], threshold=[threshold])
    job = tasker.post_recognition("TemplateMatch", params, frame).wait()
    if not job.succeeded:
        raise SystemExit(f"执行 {name} 模板匹配失败。")
    return job.get().nodes[0].recognition


def connect_controller(controller):
    if not controller.post_connection().wait().succeeded:
        raise ConnectionError(f"连接 {DEVICE} 失败，请检查 MuMu 实例和本地 ADB。")
    # 重连后也必须沿用模板坐标，Maa 同时负责将输入映射回设备实际尺寸。
    if not controller.set_screenshot_target_short_side(540):
        raise SystemExit("无法将截图短边设为 540 像素。")


def connect():
    global ADB, DEVICE
    if not DEVICE:
        DEVICE = primary_device()
    if ADB is None:
        # 多开子进程由管理器指定设备地址，只需定位本机的 ADB。
        ADB = find_adb()
    Tasker.set_stdout_level(LoggingLevelEnum.Error)
    Tasker.set_save_on_error(False)
    controller = AdbController(ADB, DEVICE, MaaAdbScreencapMethodEnum.Encode, MaaAdbInputMethodEnum.AdbShell)
    connect_controller(controller)
    resource = Resource()
    tasker = Tasker()
    if not resource.post_bundle(RESOURCE).wait().succeeded or not tasker.bind(resource, controller):
        raise SystemExit("无法加载识别素材或绑定控制器。")
    return tasker


def click(tasker, box, delay=1.25):
    if not tasker.controller.post_click(box.x + box.w // 2, box.y + box.h // 2).wait().succeeded:
        # 点击可能已生效，不能让监视任务按连接故障重新执行。
        raise SystemExit("无法确认 MuMu 点击结果，已停止以免重复操作。")
    time.sleep(delay)  # 等待界面过渡动画结束


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--click", action="store_true", help="打开日常任务并原路返回，不领取奖励")
    args = parser.parse_args()
    with single_input() if args.click else nullcontext():
        check_home(args.click)


def check_home(allow_click):
    tasker = connect()

    # 先在同一帧确认页面和目标。领取、前往只计数，不作为点击目标。
    steps = [
        ("家园", "home", "menu"),
        ("菜单", "back", "tasks"),
        ("日常任务", "daily", "back"),
        ("菜单", "tasks", "back"),
        ("家园", "home", "menu"),
    ]
    for index, (page, marker, target) in enumerate(steps):
        frame = capture(tasker.controller)
        if not recognize(tasker, frame, marker).hit:
            raise SystemExit(f"未识别到预期页面「{page}」，已停止。请从家园开始。")
        box = recognize(tasker, frame, target).box
        if box is None:
            raise SystemExit(f"在「{page}」未找到 {target}，已停止。")
        print(f"已识别「{page}」和按钮 {target}")
        if marker == "daily":
            claims = recognize(tasker, frame, "claim").filtered_results
            links = recognize(tasker, frame, "go").filtered_results
            print(f"当前可见 {len(claims)} 个领取、{len(links)} 个前往。")
        if not allow_click or index == len(steps) - 1:
            return
        click(tasker, box)


if __name__ == "__main__":
    main()
