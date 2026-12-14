"""从 MuMu 多开管理器读取本机已启动的安卓实例。"""

import json
import subprocess

from check_mumu import ADB


def discover():
    manager = ADB.with_name("MuMuManager.exe")
    try:
        # 管理器输出 UTF-8 JSON，按原始字节解析，避免使用 Windows 控制台的代码页。
        output = subprocess.check_output([manager, "info", "-v", "all"], timeout=5)
        entries = json.loads(output)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("读取 MuMu 实例超时，请检查多开管理器。") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"MuMu 实例查询失败，退出码 {exc.returncode}。") from exc
    except OSError as exc:
        raise RuntimeError(f"无法运行 {manager}，请检查 MuMu 安装路径。{exc}") from exc
    except ValueError as exc:
        raise RuntimeError("MuMu 多开管理器未返回有效的 JSON。") from exc
    if not isinstance(entries, dict) or not all(key.isdecimal() for key in entries):
        raise RuntimeError("MuMu 多开管理器返回的实例列表格式异常。")

    devices = []
    ports = set()
    # 以管理器索引为准，不混入 adb devices 同时列出的 emulator 别名。
    for key in sorted(entries, key=int):
        item = entries[key]
        if not isinstance(item, dict) or str(item.get("index")) != key or str(int(key)) != key:
            continue
        if item.get("is_process_started") is not True or item.get("is_android_started") is not True:
            continue
        port = item.get("adb_port")
        if item.get("adb_host_ip") != "127.0.0.1" or type(port) is not int or not 1 <= port <= 65535:
            continue
        if port in ports:
            continue
        ports.add(port)
        name = item.get("name")
        devices.append({
            "index": int(key),
            "name": name if isinstance(name, str) and name else f"MuMu {key}",
            "device": f"127.0.0.1:{port}",
        })
    return devices
