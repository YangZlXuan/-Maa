"""读取 540 × 960 地图小地图下方的坐标，标点或数字被遮挡时返回 None。"""

from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


# 实机坐标栏的 0 至 9 字形，均高 13 像素。数字 1 比其余数字窄。
_DIGITS = np.load(Path(__file__).parent / "resource" / "ignis_digits.npy").astype(np.float32)


def _normalize(rows):
    centered = rows - rows.mean(axis=1, keepdims=True)
    return centered / np.maximum(1, np.linalg.norm(centered, axis=1, keepdims=True))


def position(frame):
    # 地区名称和坐标位数都会改变文字起点。逗号只在底部发亮，左右括号比数字多一行。
    line = frame[200:213, 426:540].min(axis=2).astype(np.float32)
    contrast = line[10:12].min(axis=0) - line[:9].max(axis=0)
    comma = 30 + int(contrast[30:91].argmax())
    if contrast[comma] < 40:
        return None
    bottom = line[11:13].min(axis=0)
    left = np.flatnonzero(bottom[comma-30:comma-4] > 153) + comma - 30
    right = np.flatnonzero(bottom[comma+5:comma+31] > 153) + comma + 5
    if not left.size or not right.size:
        return None
    start, end = int(left[-1]), int(right[0])

    # 按字形相关度比较，消除半透明底色的亮度差。相邻像素上的重复命中保留最高分。
    candidates = []
    for width, labels in ((4, [1]), (7, [0, 2, 3, 4, 5, 6, 7, 8, 9])):
        glyphs = _DIGITS[labels, :, :width].reshape(len(labels), -1)
        windows = sliding_window_view(line, (13, width)).reshape(-1, 13 * width)
        scores = _normalize(glyphs) @ _normalize(windows).T
        for label, x in zip(*np.where(scores > 0.77)):
            center = x + (width - 1) / 2
            if start + 2.5 <= center <= end - 2.5 and abs(center - comma) >= 2.5:
                candidates.append((scores[label, x], center, str(labels[label])))
    digits = []
    for _, center, char in sorted(candidates, reverse=True):
        if all(abs(x - center) >= 4.5 for x, _ in digits):
            digits.append((center, char))

    # 拒绝漏字，避免把被图标遮住的三位数当成两位数。
    a, b = "".join(c for _, c in sorted(digits + [(comma, ",")])).split(",")
    for text, span in ((a, comma - start), (b, end - comma)):
        width = 8 * len(text) - 3 * text.count("1")
        if not 1 <= len(text) <= 3 or not 0 <= span - width <= 5:
            return None
    return int(a), int(b)
