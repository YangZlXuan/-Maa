# /// script
# requires-python = ">=3.10"
# dependencies = ["MaaFw==6.0.0", "numpy", "opencv-python-headless", "winrt-Windows.Media.Ocr", "winrt-Windows.Graphics.Imaging"]
# ///
"""运行 uv run app.py，在本机浏览器中操作杖剑助手。"""

import argparse
import json
import logging
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Event, Lock, Thread

import check_mumu
import claim_rewards
import daily_food
import gold_mining
import weekly_mines
from check_mumu import capture, connect, recognize


ADDRESS = check_mumu.DEFAULT_ADDRESS
URL = f"http://{ADDRESS[0]}:{ADDRESS[1]}"
WEB = Path(__file__).parent / "web"
DIAGNOSTICS = WEB.parent / "logs" / "diagnostics.log"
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
    "slime_status": "checking", "recovery": 0, "gold_total": 0,
    "food_map": "ignis", "food_scanned": 0, "food_total": 0, "food_last": "",
    "food_loop": 1, "food_loops": 1,
}


def instance_address(index):
    host, base = check_mumu.DEFAULT_ADDRESS
    return host, base + index


def configure_instance(index, device):
    """每个进程只在启动前绑定一次。Maa 控制器、前台检查和重连共用同一台设备。"""
    global ADDRESS, URL, DIAGNOSTICS
    ADDRESS = instance_address(index)
    URL = f"http://{ADDRESS[0]}:{ADDRESS[1]}"
    check_mumu.DEVICE = device
    folder = WEB.parent / "logs"
    if index:
        folder /= f"mumu-{index}"
    DIAGNOSTICS = folder / "diagnostics.log"
    daily_food.HISTORY = folder / "food.csv"
    state.update(instance=index, device=device, food_last=daily_food.last_time())


def log(message, level="info"):
    state["logs"].append({"time": time.strftime("%H:%M:%S"), "message": message, "level": level})
    priority = {"error": logging.ERROR, "warning": logging.WARNING}.get(level, logging.INFO)
    mode = state["watching"] or ("tasks" if state["started"] is not None else "idle")
    logger.log(priority, "%s  phase=%s mode=%s hits=%s", message, state["phase"], mode, state["hits"])


def wait_for_recovery(error, cancel):
    """每次故障共用三次机会。等待期间停止任务或接到新请求均可立即退出。"""
    with lock:
        claim_rewards.check_stop(cancel)
        if cancel is requested:
            state["ready"] = False
        attempt = state["recovery"]
        if attempt >= len(RECOVERY_DELAYS):
            raise SystemExit(f"连续 {attempt} 次恢复失败，请检查游戏画面和 MuMu。{error}") from error
        delay = RECOVERY_DELAYS[attempt]
        state["recovery"] += 1
        action = "重连 MuMu" if isinstance(error, ConnectionError) else "重新识别频道"
        log(f"{error} {delay} 秒后{action}（{attempt + 1}/{len(RECOVERY_DELAYS)}）。", "warning")
        logger.warning("恢复原因 device=%s channels=%s slime=%s", check_mumu.DEVICE, state["mine_channels"],
                       state["slime_status"], exc_info=True)
    claim_rewards.check_stop(cancel, delay)


def recovered():
    # 调用处已持有 lock。
    if state["recovery"]:
        log(f"第 {state['recovery']} 次恢复成功，继续监视。", "success")
        state["recovery"] = 0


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
        log(message, "success" if status in ("done", "collected") else "info")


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
                if watching == "mines":
                    if state["slime_status"] == "fighting":
                        claim_rewards.wait_for_slime(tasker, stop_event, report)
                    weekly_mines.watch_mines(tasker, report, stop_event, mine_channels, state["hits"])
                elif watching == "gold":
                    gold_mining.run(tasker, report, stop_event)
                elif watching == "food":
                    daily_food.run(tasker, report, stop_event, loops=state["food_loops"])
                elif pages:
                    claim_rewards.run(tasker, pages, report, stop_event, scroll_mode)
                    ready = True
                else:
                    frame = capture(tasker.controller)
                    ready = all(recognize(tasker, frame, name).hit for name in ("home", "menu"))
                break
            except (ConnectionError, weekly_mines.ChannelUnavailable) as exc:
                # 领取、提交或采集可能已经生效，不能从头重跑。
                if pages or watching in ("gold", "food"):
                    raise
                if isinstance(exc, ConnectionError):
                    tasker = None
                wait_for_recovery(exc, stop_event)
        phase, error = ("done" if pages or watching else "idle"), ""
    except claim_rewards.Stopped as exc:
        phase = "stopped"
        if watching == "gold":
            error = "已停止金矿脚本，游戏内已开始的托管可能继续。"
        elif watching == "food":
            error = "已停止采集食材。"
        else:
            error = "大矿监视已停止。" if watching == "mines" else str(exc) if pages else "检测已停止。"
    except (SystemExit, Exception) as exc:
        phase, error = "error", str(exc) or type(exc).__name__
        logger.exception("任务中断 device=%s pages=%s watching=%s", check_mumu.DEVICE, pages, watching)

    with lock:
        if pages or watching:
            state["elapsed"] = int(time.monotonic() - state["started"])
        state.update(phase=phase, ready=ready, error=error, started=None)
        if not error:
            recovered()
        state["recovery"] = 0
        if error:
            log(error, "warning" if phase == "stopped" else "error")
        elif not pages and not watching:
            log(f"已连接 MuMu 模拟器 · {check_mumu.DEVICE}", "success")
            log("星光史莱姆自动守候已开启。" + ("已识别家园，可以开始领取。" if ready else "领奖前请回家园重新检测。"), "success")
        # 没有连接或上次奇遇战斗未确认时，保留现场，避免重复点击。
        checking = not pages and not watching
        if tasker is None or (checking and error) or (phase == "error" and state["slime_status"] == "fighting"):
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
            wait_for_recovery(exc, requested)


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
            with lock:
                if requested.is_set():
                    continue
                state.update(slime_status="error", ready=False, recovery=0)
                log(f"史莱姆守候暂停，请重新检测。{str(exc) or type(exc).__name__}", "error")


def start(pages=None, scroll_mode="free", watching="", mine_channels=None, food_loops=1):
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
            state.update(food_scanned=0, food_total=0, food_loop=1, food_loops=food_loops)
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
                    state.update(recovery=0, slime_status="error", ready=False)
                    log("已停止自动重连，请在游戏恢复后重新检测。", "warning")
                    requested.set()
            elif state["phase"] in BUSY:
                return self.reply({"error": "当前操作还未结束。"}, 409)
            elif state["slime_status"] == "fighting":
                return self.reply({"error": "正在处理星光史莱姆，请等角色回到地图。"}, 409)
            elif self.path == "/api/check":
                start()
            elif self.path == "/api/gold":
                if not isinstance(data, dict) or data.get("use_stamina") is not True:
                    return self.reply({"error": "请在控制台明确选择消耗体力采集金矿。"}, 400)
                start(watching="gold")
            elif self.path == "/api/food":
                if data.get("map") != state["food_map"] or data.keys() - {"map", "loops"}:
                    return self.reply({"error": "请选择伊格尼斯采集食材。"}, 400)
                loops = data.get("loops", 1)
                if type(loops) is not int or not 1 <= loops <= 999:
                    return self.reply({"error": "食材循环次数须为 1 至 999 的整数。"}, 400)
                start(watching="food", food_loops=loops)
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
    configure_instance(0, check_mumu.DEVICE)
    serve(args.no_browser)
