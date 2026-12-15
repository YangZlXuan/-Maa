"""从 MuMu 多开管理器读取本机已启动的安卓实例。"""

import json
import os
import subprocess
import winreg
from pathlib import Path


def find_adb():
    """从 MuMu 的安装记录定位配套的 ADB 和多开管理器。"""
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer"
    roots = []
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | view) as entry:
                root = winreg.QueryValueEx(entry, "InstallLocation")[0]
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise RuntimeError(f"读取 MuMu 安装路径失败。{exc}") from exc
        if isinstance(root, str) and root.strip():
            roots.append(Path(root.strip().strip('"')))
    if os.environ.get("ProgramFiles"):
        roots.append(Path(os.environ["ProgramFiles"]) / "Netease" / "MuMu")

    for root in roots:
        folder = root / "nx_main"
        adb = folder / "adb.exe"
        if root.is_absolute() and adb.is_file() and (folder / "MuMuManager.exe").is_file():
            return adb
    raise RuntimeError("未找到 MuMu 安装路径。请安装或修复 MuMu 模拟器，确认 nx_main 目录中有 adb.exe 和 MuMuManager.exe。")


def discover(adb=None):
    manager = (adb or find_adb()).with_name("MuMuManager.exe")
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
