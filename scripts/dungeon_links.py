"""识别 540×960 聊天窗口中其他玩家分享的副本和难度。"""

import cv2
import numpy as np
from maa.define import Rect

from check_mumu import recognize
from weekly_mines import read_text


DUNGEON_NAMES = {
    "炎狱王座": "dungeon_throne",
    "永霜圣堂": "dungeon_frost_hall",
    "黑岩遗迹": "dungeon_ruins",
    "冰棱尖塔": "dungeon_ice_spire",
}
DIFFICULTIES = {
    "普通": "dungeon_normal",
    "困难": "dungeon_hard",
    "噩梦": "dungeon_nightmare",
    "炼狱": "dungeon_hell",
}


def dungeon_name(tasker, engine, frame, level):
    # 聊天链接从 x=169 开始。去掉左尖括号和“·难度”，不读发言者或聊天正文。
    end = level.x - 3
    # 预置副本均为四字名，名称与难度分别匹配，其他名称仍用 OCR。
    if abs(end - 252) <= 2:
        for name, template in DUNGEON_NAMES.items():
            if recognize(tasker, frame, template, (176, level.y - 2, 79, 21), threshold=0.88).hit:
                return name
    name = frame[level.y - 1:level.y + level.h + 1, 179:end, 1]
    padded = cv2.copyMakeBorder(name, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=34)
    return read_text(engine, cv2.resize(padded, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC))


def find_link(tasker, engine, frame, targets):
    # 绿色下划线可能占两行。仅取首行，从下往上查；右侧自己的气泡起点不同。
    green = cv2.inRange(frame, (45, 148, 114), (128, 255, 210))
    lines = np.count_nonzero(green[65:853, 170:290], axis=1) >= 96
    for y in reversed(np.flatnonzero(lines[1:] & ~lines[:-1]) + 66):
        y = int(y)
        if y < 85 or green[y, 158:166].any() or not green[y, 172:178].all():
            continue
        for difficulty, template in DIFFICULTIES.items():
            if not any(t["difficulty"] == difficulty for t in targets):
                continue
            # 微模板包含分隔点和完整难度，排除未标难度的普通组队邀请。
            level = recognize(tasker, frame, template, (198, y - 21, 265, 24), threshold=0.86).box
            if level is None:
                continue
            # 难度后的队员席位也在链接内，不能把纯文本当作可点击邀请。
            right = level.x + level.w
            if np.count_nonzero(green[level.y:level.y + level.h, level.x:right]) < 100:
                continue
            if np.count_nonzero(green[y:y+2, right:right + 48].any(axis=0)) < 28:
                continue
            name = dungeon_name(tasker, engine, frame, level)
            if any(t["name"] == name and t["difficulty"] == difficulty for t in targets):
                return name, difficulty, Rect(179, level.y, right - 179, level.h)
    return None
