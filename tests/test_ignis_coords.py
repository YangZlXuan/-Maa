"""离线拼接不同长度的坐标，不依赖模拟器或用户截图路径。"""

import unittest

import numpy as np

import ignis_coords


def map_frame(x, y, start=462):
    frame = np.zeros((960, 540, 3), dtype=np.uint8)
    line = frame[200:213, :, 0]
    line[:] = 72
    line[-2:, start] = 197
    pos = start + 2
    for char in f"{x},{y}":
        if char == ",":
            line[-4:-1, pos+1:pos+3] = 225
            pos += 4
        else:
            width = 4 if char == "1" else 7
            line[:, pos:pos+width] = ignis_coords._DIGITS[int(char), :, :width]
            pos += width + 1
    line[-2:, pos] = 196
    frame[200:213, :, 1:] = line[:, :, None]
    return frame


class PositionTest(unittest.TestCase):
    def test_coordinates_follow_label_width(self):
        for x, y, start in ((0, 1, 482), (7, 89, 475), (263, 153, 463), (119, 46, 457)):
            with self.subTest(x=x, y=y):
                self.assertEqual(ignis_coords.position(map_frame(x, y, start)), (x, y))

    def test_hidden_or_partially_covered_numbers(self):
        frame = map_frame(163, 258)
        frame[200:213, 464:468] = 72  # 遮住最左边的 1，不能把 163 误当成 63。
        self.assertIsNone(ignis_coords.position(frame))
        self.assertIsNone(ignis_coords.position(np.zeros_like(frame)))
