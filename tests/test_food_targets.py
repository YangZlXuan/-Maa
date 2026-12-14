"""离线检查食材识别范围和多目标返回。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from food_targets import FOODS, targets


class FoodTargetsTest(unittest.TestCase):
    def test_background_masks_and_controls(self):
        # 同屏两处可采目标，其他匹配点在旗帜、小地图、追踪栏和画面边沿。
        centers = [(230, 624), (330, 522), (43, 118), (464, 144), (85, 686), (14, 360), (260, 731)]
        matches = [SimpleNamespace(box=(x - 15, y - 15, 31, 31)) for x, y in centers]
        job = Mock(succeeded=True)
        job.wait.return_value = job
        job.get.return_value.nodes = [SimpleNamespace(recognition=SimpleNamespace(filtered_results=matches))]
        tasker = Mock()
        tasker.post_recognition.return_value = job
        result = targets(tasker, None)
        self.assertEqual([kind for kind, _, _ in FOODS], ["冰冻海虾", "火龙果", "蓝花"])
        for call, (kind, template, _) in zip(tasker.post_recognition.call_args_list, FOODS, strict=True):
            self.assertTrue(call.args[1].green_mask)
            self.assertEqual(call.args[1].template, [template])
            self.assertEqual([(b.x + 15, b.y + 15) for k, b in result if k == kind], centers[:2])

    def test_recognition_error_is_not_an_empty_map(self):
        tasker = Mock()
        tasker.post_recognition.return_value.wait.return_value.succeeded = False
        with self.assertRaisesRegex(SystemExit, "食材"):
            targets(tasker, None)
