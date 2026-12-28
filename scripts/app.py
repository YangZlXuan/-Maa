# /// script
# requires-python = ">=3.10"
# dependencies = ["MaaFw==6.0.0", "numpy", "opencv-python-headless", "winrt-Windows.Media.Ocr", "winrt-Windows.Graphics.Imaging", "winrt-Windows.Globalization"]
# ///
"""在项目根目录运行 uv run scripts/app.py，在本机浏览器中操作杖剑助手。"""

import argparse
import json
import logging
import re
import subprocess
import time
import webbrowser
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from threading import Event, Lock, Thread

from winrt.windows.globalization import Language
from winrt.windows.media.ocr import OcrEngine

import check_mumu
import claim_rewards
import daily_food
import dungeons
import game_restart
import gold_mining
import role_binding
import weekly_mines
from check_mumu import capture, recognize
from dungeon_links import DIFFICULTIES
from project_paths import ERROR_SCREENSHOTS, LOGS, WEB


ADDRESS = check_mumu.DEFAULT_ADDRESS
URL = f"http://{ADDRESS[0]}:{ADDRESS[1]}"
DIAGNOSTICS = LOGS / "diagnostics.log"
logger = logging.getLogger("assistant")
RECOVERY_DELAYS = (2, 5, 10)
BUSY = {"checking", "running", "stopping"}
lock = Lock()
stop_event = Event()
requested = Event()
state = {
    "device": check_mumu.DEVICE, "instance": 0, "ready": False, "phase": "idle", "selected": list(claim_rewards.PAGES),
    "results": {}, "logs": [], "started": None, "elapsed": 0, "error": "", "scroll_mode": "free",
    "watching": "", "hits": 0, "mine_channels": list(weekly_mines.CHANNELS), "mine_checked": "",
    "dungeon_targets": [], "dungeon_claim_rewards": False,
    "slime_status": "checking", "recovery": 0, "gold_total": 0,
    "role": None, "restarting": False, "ocr_warning": "",
    "food_map": "ignis", "food_scanned": 0, "food_total": 0, "food_last": "",
    "food_loop": 1, "food_loops": 1, "food_optimize": False,
}


def instance_address(index):
    host, base = check_mumu.DEFAULT_ADDRESS
    return host, base + index


def check_ocr():
    # Windows 的默认引擎可能只支持英文。缺少简体中文时仍允许领奖和守候。
    try:
        if OcrEngine.try_create_from_language(Language("zh-Hans")) is not None:
            return ""
        reason = "未安装 Windows 简体中文 OCR。"
    except OSError as exc:
        reason = f"无法加载 Windows 简体中文 OCR。{exc}"
    message = (f"{reason}请在 Windows 设置的“时间和语言”中安装中文（简体）的光学字符识别功能，"
               "然后重启助手。采矿、采集食材、副本和自动重启暂不可用。")
    print(message, flush=True)
    return message


def configure_instance(index, device):
    """每个进程首次连接前绑定一次。Maa 控制器、前台检查和重连共用同一台设备。"""
    global ADDRESS, URL, DIAGNOSTICS
    ADDRESS = instance_address(index)
    URL = f"http://{ADDRESS[0]}:{ADDRESS[1]}"
    folder = LOGS
    if index:
        folder /= f"mumu-{index}"
    DIAGNOSTICS = folder / "diagnostics.log"
    daily_food.HISTORY = folder / "food.csv"
    state.update(instance=index, device=device, food_last=daily_food.last_time(), role=None)
    check_mumu.DEVICE = device
    try:
        state["role"] = role_binding.load(folder, device)
    except (ValueError, OSError) as exc:
        log(f"读取本机角色设置失败。{exc}", "error")


def connect():
    # 单开允许先开网页再启动模拟器。尚未找到 0 号时，点“重新检测”会再次查找。
    if not check_mumu.DEVICE:
        device = check_mumu.primary_device()
        with lock:
            configure_instance(0, device)
    return check_mumu.connect()


def log(message, level="info"):
    state["logs"].append({"time": time.strftime("%H:%M:%S"), "message": message, "level": level})
    priority = {"error": logging.ERROR, "warning": logging.WARNING}.get(level, logging.INFO)
    mode = state["watching"] or ("tasks" if state["started"] is not None else "idle")
    logger.log(priority, "%s  phase=%s mode=%s hits=%s", message, state["phase"], mode, state["hits"])


def save_error_screenshots(cancel):
    """只截出错实例的游戏画面，截图失败不能覆盖原来的异常。"""
    device = check_mumu.DEVICE
    if not device or not check_mumu.ADB:
        logger.warning("模拟器尚未连接，无法保存异常截图。")
        return
    folder = ERROR_SCREENSHOTS / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    instance = state["instance"]
    saved = 0
    for number in range(1, 4):
        if cancel.wait(0 if number == 1 else 0.5):
            break
        try:
            if check_mumu.foreground() != check_mumu.GAME_PACKAGE:
                logger.warning("MuMu %s 游戏不在前台，已停止异常截图。", instance)
                break
            # 用绑定设备的原始 PNG，识别控制器失效时也无需重连或操作游戏。
            image = subprocess.run(
                [check_mumu.ADB, "-s", device, "exec-out", "screencap", "-p"],
                capture_output=True, check=True, timeout=3,
            ).stdout
            if not image.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("MuMu 未返回 PNG 截图。")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"mumu-{instance}-{number}.png").write_bytes(image)
            saved += 1
        except (SystemExit, Exception) as exc:
            logger.warning("MuMu %s 第 %d 张异常截图保存失败。%s", instance, number, exc)
    if saved:
        logger.info("MuMu %s 已保存 %d/3 张异常截图，目录 %s", instance, saved, folder)


def wait_for_recovery(error, cancel):
    """只有三次恢复均失败且已绑定角色时，才重启一次游戏。"""
    with lock:
        claim_rewards.check_stop(cancel)
        if cancel is requested:
            state["ready"] = False
        role = state["role"]
        if isinstance(error, check_mumu.GameClosed) and not role:
            raise SystemExit(f"{error}未绑定角色，未重启游戏。") from error
        attempt = state["recovery"]
        if attempt < len(RECOVERY_DELAYS):
            delay = RECOVERY_DELAYS[attempt]
            state["recovery"] += 1
            action = "重连 MuMu" if isinstance(error, ConnectionError) else "重新识别频道"
            log(f"{error} {delay} 秒后{action}（{attempt + 1}/{len(RECOVERY_DELAYS)}）。", "warning")
        else:
            if not role:
                raise SystemExit(f"连续 {attempt} 次恢复失败，未绑定角色，未重启游戏。{error}") from error
            if state["restarting"]:
                raise SystemExit(f"重启游戏后仍未恢复，已停止。{error}") from error
            state.update(restarting=True, ready=False)
            log(f"连续 {attempt} 次恢复失败，正在重启《杖剑传说》。", "warning")
        logger.warning("恢复原因 device=%s channels=%s slime=%s", check_mumu.DEVICE, state["mine_channels"],
                       state["slime_status"], exc_info=error)
    if attempt < len(RECOVERY_DELAYS):
        claim_rewards.check_stop(cancel, delay)
        return None

    def progress(message):
        with lock:
            claim_rewards.check_stop(cancel)
            log(message)

    # 截图和输入不持有服务锁，前端可在整个登录过程中停止。
    tasker = game_restart.restart(role, cancel, progress)
    with lock:
        claim_rewards.check_stop(cancel)
        state["slime_status"] = "watching"
    return tasker


def recovered(message="继续监视"):
    # 调用处已持有 lock。
    if state["recovery"]:
        action = "游戏重启" if state["restarting"] else f"第 {state['recovery']} 次"
        log(f"{action}恢复成功，{message}。", "success")
        state.update(recovery=0, restarting=False)


def recover_frame(controller, error):
    """保留任务调用位置，只重连原设备并补读画面，不重发任何输入。"""
    while state["recovery"] < len(RECOVERY_DELAYS):
        wait_for_recovery(error, stop_event)
        try:
            check_mumu.connect_controller(controller)
            claim_rewards.check_stop(stop_event)
            frame = check_mumu.read_frame(controller)
        except check_mumu.GameClosed:
            raise
        except ConnectionError as exc:
            claim_rewards.check_stop(stop_event)
            error = exc
            continue
        with lock:
            claim_rewards.check_stop(stop_event)
            recovered("已重新读取游戏画面，从中断处继续任务")
        return frame
    raise ConnectionError(f"连续 {len(RECOVERY_DELAYS)} 次重连仍无法读取游戏画面。{error}") from error


def report(page, status, count, message):
    with lock:
        if page == "mines" and status == "checked":
            # 控制台每秒读取全部日志，长时间守候只更新最近巡查时间。
            state["mine_checked"] = time.strftime("%H:%M:%S")
            logger.info("已完成巡查，返回界域 channels=%s hits=%s", state["mine_channels"], count)
            return
        if page == "slime":
            if status == "fighting":
                # 空闲识别期间若刚收到新任务，由新任务检查当前画面，避免使用旧坐标。
                claim_rewards.check_stop(requested)
            state["slime_status"] = status
        elif page == "mines":
            if status == "monitoring":
                recovered()
            state["hits"] = count
        elif page == "dungeons":
            # 入队、战斗开始和返回频道都不代表已通关。
            if status == "win":
                state["hits"] = count
        elif page == "gold":
            if status == "planned":
                state["gold_total"] = count
            else:
                state["hits"] = count
        elif page == "food":
            # 视野数只更新进度条，采集成功时才读取本地记录的时间。
            if status == "scanned":
                state["food_scanned"] = count
                return
            if status == "loop":
                # 切换轮次只重置本轮视野数，掉落次数和计时跨轮累计。
                state.update(food_loop=count, food_scanned=0)
            elif status == "planned":
                state["food_total"] = count
            else:
                state["hits"] = count
                if status == "collected":
                    state["food_last"] = daily_food.last_time()
        elif page:
            state["results"][page] = {"status": status, "count": count}
        log(message, "success" if status in ("done", "collected", "win") else "info")


def run_task(pages, scroll_mode, watching, mine_channels):
    tasker = None
    ready = False
    try:
        while True:
            try:
                claim_rewards.check_stop(stop_event)
                if tasker is None:
                    tasker = connect()
                claim_rewards.check_stop(stop_event)
                with lock:
                    if state["slime_status"] == "checking":
                        state["slime_status"] = "watching"
                if not watching and not pages:
                    frame = capture(tasker.controller)
                    ready = all(recognize(tasker, frame, name).hit for name in ("home", "menu"))
                    break
                with check_mumu.recover_reads(recover_frame):
                    if watching == "mines":
                        if state["slime_status"] == "fighting":
                            claim_rewards.wait_for_slime(tasker, stop_event, report)
                        weekly_mines.watch_mines(tasker, report, stop_event, mine_channels, state["hits"])
                    elif watching == "gold":
                        gold_mining.run(tasker, report, stop_event)
                    elif watching == "food":
                        daily_food.run(tasker, report, stop_event, loops=state["food_loops"],
                                       optimize=state["food_optimize"])
                    elif watching == "dungeons":
                        dungeons.watch_dungeons(tasker, report, stop_event, state["dungeon_targets"],
                                                 claim_rewards=state["dungeon_claim_rewards"])
                    elif pages:
                        claim_rewards.run(tasker, pages, report, stop_event, scroll_mode)
                        ready = True
                break
            except (ConnectionError, weekly_mines.ChannelUnavailable) as exc:
                # 读画面已经在任务内恢复。领取、提交、采集或入队可能已经生效，不能从头重跑。
                if pages or watching in ("gold", "food", "dungeons"):
                    raise
                if isinstance(exc, ConnectionError):
                    tasker = None
                tasker = wait_for_recovery(exc, stop_event) or tasker
        phase, error = ("done" if pages or watching else "idle"), ""
    except claim_rewards.Stopped as exc:
        phase = "stopped"
        if watching == "gold":
            error = "已停止金矿脚本，游戏内已开始的托管可能继续。"
        elif watching == "food":
            error = "已停止采集食材。"
        elif watching == "dungeons":
            error = "已停止副本监视，游戏内已加入的队伍或战斗可能继续。"
        else:
            error = "大矿监视已停止。" if watching == "mines" else str(exc) if pages else "检测已停止。"
    except (SystemExit, Exception) as exc:
        phase, error = "error", str(exc) or type(exc).__name__
        logger.exception("任务中断 device=%s pages=%s watching=%s", check_mumu.DEVICE, pages, watching)
        save_error_screenshots(stop_event)

    with lock:
        if pages or watching:
            state["elapsed"] = int(time.monotonic() - state["started"])
        state.update(phase=phase, ready=ready, error=error, started=None)
        if not error:
            recovered()
        # 若重连期间手动停止，也不能把失联的控制器交给空闲守候再次重连。
        recovery_interrupted = state["restarting"] or state["recovery"] > 0
        state.update(recovery=0, restarting=False)
        if error:
            log(error, "warning" if phase == "stopped" else "error")
        elif not pages and not watching:
            log(f"已连接 MuMu 模拟器 · {check_mumu.DEVICE}", "success")
            log("星光史莱姆自动守候已开启。" + ("已识别家园，可以开始领取。" if ready else "领奖前请回家园重新检测。"), "success")
        # 没有连接或上次奇遇战斗未确认时，保留现场，避免重复点击。
        checking = not pages and not watching
        if (recovery_interrupted or tasker is None or (checking and error)
                or (phase == "error" and state["slime_status"] == "fighting")):
            state["slime_status"] = "error"
            return None
    return tasker


def watch_idle(tasker):
    while True:
        try:
            if tasker is None:
                tasker = connect()
                capture(tasker.controller)  # 确认游戏前台和截图已恢复
            # 停止任务或重连时角色可能已经在战斗，不能再次点击同一只。
            if state["slime_status"] == "fighting":
                claim_rewards.wait_for_slime(tasker, requested, report)
            with lock:
                claim_rewards.check_stop(requested)
                recovered()
            claim_rewards.watch_slimes(tasker, report, requested)
            return
        except ConnectionError as exc:
            tasker = None
            tasker = wait_for_recovery(exc, requested)


def worker():
    """同一线程串行操作 MuMu，任务结束后原地守候，避免两个识别循环同时点击。"""
    while requested.wait():
        with lock:
            requested.clear()
            if state["phase"] not in BUSY:
                continue  # 仅唤醒线程取消空闲守候的重连，没有新任务
            watching = state["watching"]
            pages = state["selected"] if state["started"] is not None and not watching else None
            mode, channels = state["scroll_mode"], state["mine_channels"]
        tasker = run_task(pages, mode, watching, channels)
        if tasker is None:
            continue
        try:
            watch_idle(tasker)
        except claim_rewards.Stopped:
            continue  # 已收到下一项任务
        except (SystemExit, Exception) as exc:
            logger.exception("自动守候中断 device=%s", check_mumu.DEVICE)
            save_error_screenshots(requested)
            with lock:
                if requested.is_set():
                    continue
                state.update(slime_status="error", ready=False, recovery=0, restarting=False)
                log(f"史莱姆守候暂停，请重新检测。{str(exc) or type(exc).__name__}", "error")


def start(pages=None, scroll_mode="free", watching="", mine_channels=None, food_loops=1,
          dungeon_targets=None, dungeon_claim_rewards=False, food_optimize=False):
    stop_event.clear()
    if pages or watching:
        state.update(phase="running", results={}, started=time.monotonic(), elapsed=0, hits=0, gold_total=0)
        if pages:
            state["selected"] = pages
            state["scroll_mode"] = scroll_mode
        if watching == "mines":
            state["mine_channels"] = mine_channels
            state["mine_checked"] = ""
        elif watching == "food":
            state.update(food_scanned=0, food_total=0, food_loop=1, food_loops=food_loops,
                         food_optimize=food_optimize)
        elif watching == "dungeons":
            state.update(dungeon_targets=dungeon_targets, dungeon_claim_rewards=dungeon_claim_rewards)
    else:
        state.update(phase="checking", ready=False)
        log("正在检测模拟器和游戏画面…")
    state.update(error="", watching=watching, slime_status="checking", recovery=0)
    logger.info("启动 device=%s pages=%s scroll=%s watching=%s channels=%s",
                check_mumu.DEVICE, pages, scroll_mode, watching, mine_channels)
    requested.set()


class LocalServer(ThreadingHTTPServer):
    # Windows 上禁止两个服务同时占用同一设备的控制端口。
    allow_reuse_address = False


def read_command(request, origin):
    if request.headers.get("Origin") != origin or request.headers.get("Host") != origin.split("//")[1]:
        request.reply({"error": "仅允许本机助手页面操作。"}, 403)
        return None
    try:
        length = int(request.headers.get("Content-Length", "0"))
        if not 0 < length <= 1024 or request.headers.get_content_type() != "application/json":
            raise ValueError
        data = json.loads(request.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError
        return data
    except ValueError:
        request.reply({"error": "请求格式错误。"}, 400)
        return None


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def reply(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        super().end_headers()

    def do_GET(self):
        if self.path == "/api/diagnostics":
            if self.headers.get("Host") != URL.split("//")[1]:
                return self.reply({"error": "仅允许本机助手页面下载。"}, 403)
            try:
                body = DIAGNOSTICS.read_bytes()
            except OSError as exc:
                return self.reply({"error": f"无法读取诊断日志。{exc}"}, 500)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="diagnostics.log"')
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/api/status":
            return super().do_GET()
        with lock:
            snapshot = dict(state, logs=state["logs"].copy(), results=state["results"].copy())
            if state["started"] is not None:
                snapshot["elapsed"] = int(time.monotonic() - state["started"])
        self.reply(snapshot)

    def do_POST(self):
        data = read_command(self, URL)
        if data is None:
            return
        if self.headers.get("X-MuMu-Device", state["device"]) != state["device"]:
            return self.reply({"error": "设备已变化，请重新发现设备。"}, 409)

        with lock:
            if self.path == "/api/clear":
                state["logs"].clear()
            elif self.path == "/api/stop":
                if state["phase"] in ("running", "checking"):
                    state["phase"] = "stopping"
                    logger.info("用户请求停止 watching=%s recovery=%s", state["watching"], state["recovery"])
                    stop_event.set()
                elif state["recovery"] and state["phase"] != "stopping":
                    state.update(recovery=0, restarting=False, slime_status="error", ready=False)
                    log("已停止自动重连，请在游戏恢复后重新检测。", "warning")
                    requested.set()
            elif state["phase"] in BUSY or state["recovery"]:
                return self.reply({"error": "当前操作还未结束。"}, 409)
            elif state["slime_status"] == "fighting":
                return self.reply({"error": "正在处理星光史莱姆，请等角色回到地图。"}, 409)
            elif self.path == "/api/role":
                if not state["device"]:
                    return self.reply({"error": "请先连接 MuMu 再设置角色绑定。"}, 409)
                if data.keys() != {"role"}:
                    return self.reply({"error": "请指定绑定角色，或选择解除绑定。"}, 400)
                try:
                    role_binding.save(DIAGNOSTICS.parent, state["device"], data["role"])
                    state["role"] = role_binding.load(DIAGNOSTICS.parent, state["device"])
                except ValueError as exc:
                    return self.reply({"error": str(exc)}, 400)
                except OSError as exc:
                    return self.reply({"error": f"无法保存角色绑定。{exc}"}, 500)
                log("已绑定重启登录角色。" if state["role"] else "已解除角色绑定，自动重启已关闭。")
            elif self.path == "/api/check":
                start()
            elif self.path == "/api/gold":
                if not isinstance(data, dict) or data.get("use_stamina") is not True:
                    return self.reply({"error": "请在控制台明确选择消耗体力采集金矿。"}, 400)
                start(watching="gold")
            elif self.path == "/api/food":
                if data.get("map") != state["food_map"] or data.keys() - {"map", "loops", "optimize"}:
                    return self.reply({"error": "请选择伊格尼斯采集食材。"}, 400)
                loops = data.get("loops", 1)
                if type(loops) is not int or not 1 <= loops <= 999:
                    return self.reply({"error": "食材循环次数须为 1 至 999 的整数。"}, 400)
                optimize = data.get("optimize", False)
                if not isinstance(optimize, bool):
                    return self.reply({"error": "请检查食材优化搜索选项。"}, 400)
                start(watching="food", food_loops=loops, food_optimize=optimize)
            elif self.path == "/api/dungeons":
                items = data.get("targets")
                if (data.keys() - {"targets", "claim_rewards"} or not isinstance(items, list)
                        or not 1 <= len(items) <= 12):
                    return self.reply({"error": "请选择 1 至 12 组副本和难度。"}, 400)
                claim = data.get("claim_rewards", False)
                if not isinstance(claim, bool):
                    return self.reply({"error": "请检查副本领奖选项。"}, 400)
                targets = []
                for item in items:
                    if not isinstance(item, dict) or item.keys() != {"name", "difficulty"}:
                        return self.reply({"error": "每组目标须包含副本名和难度。"}, 400)
                    if (not isinstance(item["name"], str)
                            or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,12}", item["name"])):
                        return self.reply({"error": "副本名须为 2 至 12 个汉字、字母或数字。"}, 400)
                    if item["name"] == "冰棱尖塔" and item["difficulty"] not in ("普通", "困难"):
                        return self.reply({"error": "冰棱尖塔仅支持普通和困难难度。"}, 400)
                    if not isinstance(item["difficulty"], str) or item["difficulty"] not in DIFFICULTIES:
                        return self.reply({"error": "请选择普通、困难、噩梦或炼狱难度。"}, 400)
                    if item not in targets:
                        targets.append(item)
                start(watching="dungeons", dungeon_targets=targets, dungeon_claim_rewards=claim)
            elif self.path == "/api/mines":
                channels = data.get("channels") if isinstance(data, dict) else None
                if (not isinstance(channels, list) or "realm" not in channels
                        or any(not isinstance(c, str) or c not in weekly_mines.CHANNELS for c in channels)):
                    return self.reply({"error": "请刷新控制台并检查大矿监视频道。"}, 400)
                start(watching="mines", mine_channels=[c for c in weekly_mines.CHANNELS if c in channels])
            elif self.path == "/api/start":
                if not state["ready"]:
                    return self.reply({"error": "请先检测游戏家园。"}, 409)
                if not isinstance(data, dict):
                    return self.reply({"error": "请刷新控制台后重新选择任务。"}, 400)
                pages = data.get("pages")
                mode = data.get("scroll_mode", "free")
                if not isinstance(pages, list) or not pages or any(p not in list(claim_rewards.PAGES) for p in pages):
                    return self.reply({"error": "请选择有效的任务。"}, 400)
                if not isinstance(mode, str) or mode not in claim_rewards.SCROLL_MODES or (mode != "free" and "commission" not in pages):
                    return self.reply({"error": "请检查委托任务和卷轴设置。"}, 400)
                start([p for p in claim_rewards.PAGES if p in pages], mode)
            else:
                return self.reply({"error": "未知操作。"}, 404)
        self.reply({"ok": True})

    def log_request(self, code="-", size="-"):
        if str(code) != "200":
            super().log_request(code, size)


def serve(no_browser, ready=None):
    with LocalServer(ADDRESS, Handler) as server:
        DIAGNOSTICS.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(DIAGNOSTICS, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(filename)s:%(lineno)d %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        state["ocr_warning"] = check_ocr()
        print(f"杖剑助手  {URL}   关闭此窗口或按 Ctrl+C 退出。", flush=True)
        start()
        Thread(target=worker, daemon=True).start()
        if ready is not None:
            ready.send(None)
            ready.close()
        if not no_browser:
            webbrowser.open(URL)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            stop_event.set()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="只启动服务")
    args = parser.parse_args()
    serve(args.no_browser)
