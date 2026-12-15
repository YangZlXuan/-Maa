"""540×960 角色列表、登录页和游戏内的角色核对，不操作设备。"""

import cv2
import numpy as np
from maa.define import Rect

from weekly_mines import read_text


def _read(engine, gray, scale):
    enlarged = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return read_text(engine, enlarged)


def login_server(engine, frame, server):
    # 服务器名靠右对齐，较长的手填位面名要向左多读几字。
    left = max(0, 389 - 15 * max(0, len(server) - 4))
    # 动态插画明暗变化很大，按实测白字亮度 226 固定拉伸，避免每帧归一化改变笔画。
    label = frame[33:57, left:462].min(axis=2)
    text = np.clip((label.astype(np.float32) - 152) * 255 / (226 - 152), 0, 255).astype(np.uint8)
    enlarged = cv2.resize(text, None, fx=2.25, fy=2.5, interpolation=cv2.INTER_CUBIC)
    return read_text(engine, enlarged)


def player_name(engine, frame):
    label = cv2.cvtColor(frame[11:34, 80:212], cv2.COLOR_BGR2GRAY)
    x, y, w, h = cv2.boundingRect(cv2.inRange(label, 190, 255))
    if not w:
        return ""
    # 只保留昵称白字的范围，避免地图背景和头像干扰短名字。
    text = cv2.copyMakeBorder(label[y:y+h, x:x+w], 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=65)
    return _read(engine, text, 1.5)


def _card_text(engine, label, *, nickname=False):
    # 用深色描边圈出文字，填黑卡片背景并统一留白。避免高亮和白底改变 OCR 分词。
    gray = cv2.cvtColor(label, cv2.COLOR_BGR2GRAY)
    outline = cv2.inRange(gray, 0, 175)
    x, y, w, h = cv2.boundingRect(outline)
    if not w:
        return ""
    contours, _ = cv2.findContours(outline, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mask = cv2.drawContours(np.zeros_like(gray), contours, -1, 255, cv2.FILLED)
    # 位面字较粗，昵称笔画较细，要保留更多边缘灰度。两者的白字亮度均约为 226。
    low, scale = (100, 1.5) if nickname else (155, 2.5)
    text = np.clip((gray.astype(np.float32) - low) * 255 / (226 - low), 0, 255).astype(np.uint8)
    ink = cv2.bitwise_and(text, mask)[y:y+h, x:x+w]
    padded = cv2.copyMakeBorder(ink, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=0)
    return _read(engine, padded, scale)


def find_role(engine, frame, role):
    # 绿色状态点跟随角色卡移动，底部图例和处于维护状态的位面不参与选择。
    dots = cv2.inRange(frame[210:795, 48:72], (25, 168, 92), (70, 206, 148))
    if not dots.any():
        # 过期的登录会话也会打开“选择位面”，但没有任何可用角色。
        notice = _read(engine, frame[224:272, 180:362, 1], 2)
        if "登录验证失败" in notice:
            raise SystemExit("游戏提示“登录验证失败”，请重新登录。未选择角色。")
        raise SystemExit("角色列表中没有可用角色，请检查游戏登录状态和位面维护提示。")
    _, _, stats, _ = cv2.connectedComponentsWithStats(dots)
    matches = []
    found_server = False
    for _, top, width, height, area in stats[1:]:
        if not (7 <= width <= 11 and 7 <= height <= 11 and area >= 40):
            continue
        y = 210 + int(top + height // 2)
        if y < 237 or y + 20 > 795:
            continue
        server = _card_text(engine, frame[y-19:y+20, 76:217])
        if not server or server != role["server"]:
            continue
        found_server = True
        name = _card_text(engine, frame[y-27:y+4, 291:447], nickname=True)
        if name and name == role["name"]:
            matches.append(Rect(76, y - 19, 141, 39))
    if not matches:
        if found_server:
            raise SystemExit("未在绑定位面核对到匹配的角色名，已停止，未选择其他角色。")
        raise SystemExit("未在可见角色列表中识别到可用的绑定位面，已停止。")
    if len(matches) > 1:
        raise SystemExit("可见列表中有多个相同位面和角色名的匹配项，无法确定角色，已停止。")
    return matches[0]
