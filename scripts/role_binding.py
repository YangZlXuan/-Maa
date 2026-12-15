"""在每个 MuMu 实例的本机日志目录保存角色绑定。"""

import json
from pathlib import Path


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.name} 不是有效的 UTF-8 JSON 文件。") from exc


def _role(value) -> dict:
    if not isinstance(value, dict) or value.keys() != {"name", "server"}:
        raise ValueError("角色信息应只包含 name 和 server。")
    if not all(isinstance(item, str) and item.strip() for item in value.values()):
        raise ValueError("角色名和服务器必须是非空字符串。")
    return {key: item.strip() for key, item in value.items()}


def _device(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("设备地址必须是非空字符串。")
    return value.strip()


def load(folder: Path, device: str) -> dict | None:
    device = _device(device)
    try:
        data = _read(folder / "role_binding.json")
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or data.keys() != {"device", "role"}:
        raise ValueError("role_binding.json 应只包含 device 和 role。")
    role = _role(data["role"])
    return role if _device(data["device"]) == device else None


def save(folder: Path, device: str, role: dict | None) -> None:
    path = folder / "role_binding.json"
    if role is None:
        if load(folder, device) is not None:
            path.unlink()
        return
    data = {"device": _device(device), "role": _role(role)}
    folder.mkdir(parents=True, exist_ok=True)
    # 写完再替换，避免写入中断损坏上一次绑定。
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
