# /// script
# requires-python = ">=3.10"
# dependencies = ["MaaFw==6.0.0", "numpy", "opencv-python-headless", "winrt-Windows.Media.Ocr", "winrt-Windows.Graphics.Imaging", "winrt-Windows.Globalization"]
# ///
"""本机多开控制台。复用已启动的单开服务，接入新实例时才启动独立进程。"""

import argparse
import json
import re
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException
from multiprocessing import Pipe, Process
from threading import Lock

import app
from mumu_instances import discover

ADDRESS = ("127.0.0.1", 17634)
URL = f"http://{ADDRESS[0]}:{ADDRESS[1]}"
COMMAND = re.compile(r"/api/([0-9]{1,5})/(connect|check|start|stop|mines|gold|food|dungeons|role)")


def worker_url(index):
    host, port = app.instance_address(index)
    return f"http://{host}:{port}"


def worker_request(item, command="status", data=None):
    """只向固定本机端口发送现有单机命令，不接受浏览器提供的 URL。"""
    index = item["index"]
    client = HTTPConnection(*app.instance_address(index), timeout=1)
    try:
        try:
            client.connect()
        except (ConnectionRefusedError, TimeoutError):
            if command == "status":
                return None
            raise RuntimeError("实例服务未连接，请重新接入。")
        headers = {"Origin": worker_url(index), "X-MuMu-Device": item["device"],
                   "Content-Type": "application/json"}
        # 中文副本名用 UTF-8 转发，避免 Unicode 转义后超过单机请求长度限制。
        body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        client.request("GET" if data is None else "POST", "/api/" + command, body, headers)
        response = client.getresponse()
        result = json.loads(response.read())
        if not isinstance(result, dict):
            raise RuntimeError("本机控制端口未返回有效的实例状态。")
        if response.status != 200:
            raise RuntimeError(result.get("error") or f"实例服务返回 HTTP {response.status}。")
        if command == "status":
            # 已运行的单开版也提供 device，按实际绑定判断能否接管。
            if index == 0 and result.get("instance") == 0 and result.get("device") == "":
                raise RuntimeError("单开助手尚未连接 0 号实例，请在单开助手中点击“重新检测”。")
            if result.get("device") != item["device"] or result.get("instance", 0) != index:
                raise RuntimeError("控制端口与当前设备不一致，已阻止操作。")
            result["logs"] = result["logs"][-1:]
        return result
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"无法读取 MuMu {index} 的服务响应。{exc}") from exc
    finally:
        client.close()


def describe(item):
    row = dict(item, url=worker_url(item["index"]) + "/?multi=1", state=None, error="")
    try:
        row["state"] = worker_request(item)
    except RuntimeError as exc:
        row["error"] = str(exc)
    return row


def run_instance(item, ready):
    try:
        app.configure_instance(item["index"], item["device"])
        app.serve(no_browser=True, ready=ready)
    except Exception as exc:
        if ready.closed:
            raise
        ready.send(f"启动 MuMu {item['index']} 的助手失败。{exc}")
    finally:
        ready.close()


class Manager:
    def __init__(self):
        self.lock = Lock()
        self.devices = []
        self.error = ""
        self.ocr_warning = app.check_ocr()
        self.refresh()

    def refresh(self):
        try:
            self.devices = discover()
            self.error = ""
        except RuntimeError as exc:
            # 管理器出错时仍可查看现有工作进程并停止任务。
            self.error = str(exc)

    def status(self):
        devices = self.devices
        with ThreadPoolExecutor(max_workers=min(8, len(devices) or 1)) as pool:
            return {"instances": list(pool.map(describe, devices)), "error": self.error, "ocr_warning": self.ocr_warning}

    def control(self, index, command, body):
        if command == "stop":
            devices = self.devices
        else:
            devices = discover()
        item = next((d for d in devices if d["index"] == index), None)
        if item is None or item["device"] != body.get("device"):
            raise RuntimeError("设备已退出或地址变化，请重新发现设备。")
        if command == "connect":
            with self.lock:
                if worker_request(item) is None:
                    self.launch(item)
            return {"ok": True}
        data = body.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("任务参数格式错误。")
        if worker_request(item) is None:
            raise RuntimeError("请先接入该设备。")
        return worker_request(item, command, data)

    def launch(self, item):
        # 新进程在成功独占控制端口后才创建游戏线程。等待一次就绪通知，不重发任务。
        receive, send = Pipe(duplex=False)
        with receive, send:
            process = Process(target=run_instance, args=(item, send), daemon=True)
            process.start()
            send.close()
            if not receive.poll(10):
                process.terminate()
                process.join()
                raise RuntimeError("启动实例服务超时，已关闭本次新进程。")
            try:
                error = receive.recv()
            except EOFError as exc:
                raise RuntimeError("实例服务在启动时退出。") from exc
            if error:
                raise RuntimeError(error)


class MultiHandler(app.Handler):
    def do_GET(self):
        if self.headers.get("Host") != URL.split("//")[1]:
            return self.reply({"error": "仅允许本机助手页面访问。"}, 403)
        if self.path == "/api/instances":
            return self.reply(self.server.manager.status())
        if self.path.startswith("/api/"):
            return self.reply({"error": "未知操作。"}, 404)
        if self.path.split("?")[0] in ("/", "/index.html"):
            self.path = "/multi.html"
        return super().do_GET()

    def do_POST(self):
        body = app.read_command(self, URL)
        if body is None:
            return
        manager = self.server.manager
        if self.path == "/api/refresh":
            manager.refresh()
            return self.reply({"ok": True})
        match = COMMAND.fullmatch(self.path)
        if not match:
            return self.reply({"error": "未知操作。"}, 404)
        try:
            result = manager.control(int(match[1]), match[2], body)
        except (OSError, RuntimeError) as exc:
            return self.reply({"error": str(exc)}, 409)
        self.reply(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="只启动服务")
    args = parser.parse_args()
    with app.LocalServer(ADDRESS, MultiHandler) as server:
        server.manager = Manager()
        print(f"杖剑助手 · 多开管理  {URL}   按 Ctrl+C 退出。", flush=True)
        if not args.no_browser:
            webbrowser.open(URL)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("正在关闭多开管理及本次接入的新进程。")


if __name__ == "__main__":
    main()
