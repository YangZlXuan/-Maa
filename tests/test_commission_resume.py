"""离线回放委托托管、史莱姆和战后追踪栏，不连接模拟器。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import claim_rewards as rewards


def map_frame(*, done=False, slime=False):
    frame = np.zeros((960, 540, 3), dtype=np.uint8)
    frame[0, 0, 0] = slime
    frame[671:691, 22:42] = 100  # 原委托图标
    frame[671:688, 74:84] = (225, 225, 225) if done else (80, 80, 255)
    frame[32:48, 475:485] = 225
    return frame


class CommissionResumeTest(unittest.TestCase):
    def run_map(self, activity, after, frames, *, missing_button=None):
        # 只模拟时间和屏幕。保留实际的托管窗口检查、点击顺序和进度判断。
        now = 0

        def wait(delay):
            nonlocal now
            now += delay
            return False

        def color_match(_, params, frame):
            x, y, w, h = params.roi
            white = frame[y:y+h, x:x+w].min(axis=2) >= 210
            result = SimpleNamespace(hit=np.count_nonzero(white) >= params.count)
            job = Mock(succeeded=True)
            job.wait.return_value = job
            job.get.return_value = SimpleNamespace(nodes=[SimpleNamespace(recognition=result)])
            return job

        def recognize(_, frame, name, roi=None):
            if name == missing_button and self.clicks.count("hunt_gear") == 2:
                return SimpleNamespace(hit=False, box=None)
            box = SimpleNamespace(x=186, y=666, w=30, h=30, name=name)
            return SimpleNamespace(hit=name != "enter_map", box=box)

        self.clicks = []
        tasker = SimpleNamespace(controller=object(), post_recognition=color_match)
        done = map_frame(done=True)
        images = iter([None, map_frame(slime=True), *frames] + [done] * 24)
        with patch.multiple(
            rewards, capture=lambda _: next(images), monotonic=lambda: now,
            click=lambda _, box, delay: self.clicks.append(box.name), recognize=recognize,
            wait_for_map=Mock(side_effect=[map_frame(), "home"]),
            slime_target=lambda _, frame: bool(frame[0, 0, 0]),
            fight_slime=Mock(return_value=after),
            open_tasks=Mock(), read_page=Mock(return_value="commission"),
        ):
            result = rewards.map_commission(tasker, None, activity, Mock(), 0, SimpleNamespace(wait=wait))
        self.assertEqual(result, "commission")
        self.assertEqual(self.clicks[-2:], ["back", "tab_commission"])

    def test_resume_only_original_remaining_task(self):
        for activity in ("击杀", "采集"):
            with self.subTest(activity=activity):
                frame = map_frame()
                # 金色闪电动画不等于体力数字改变。
                frame[32:48, 443:453] = (0, 220, 255)
                self.run_map(activity, map_frame(), [frame] * 48)
                self.assertEqual(self.clicks.count("hunt_gear"), 2)
                self.assertEqual(self.clicks.count("auto_start"), 2)

    def test_slime_on_last_action(self):
        self.run_map("击杀", map_frame(done=True), [])
        self.assertEqual(self.clicks.count("auto_start"), 1)

    def test_resume_checks_activity_again(self):
        for activity, missing in (("击杀", "kill_count"), ("采集", "gather_count")):
            with self.subTest(activity=activity), self.assertRaisesRegex(SystemExit, missing):
                self.run_map(activity, map_frame(), [map_frame()] * 30, missing_button=missing)
            self.assertEqual(self.clicks.count("auto_start"), 1)

    def test_second_slime_before_resume(self):
        frames = [map_frame()] * 10 + [map_frame(slime=True)] + [map_frame()] * 12
        self.run_map("采集", map_frame(), frames)
        self.assertEqual(self.clicks.count("auto_start"), 1)

    def test_game_already_resumed(self):
        for area in ((slice(671, 675), slice(74, 84)), (slice(32, 36), slice(475, 485))):
            with self.subTest(area=area):
                changed = map_frame()
                changed[area] = 0
                self.run_map("采集", map_frame(), [changed] * 32)
                self.assertEqual(self.clicks.count("hunt_gear"), 1)

    def test_running_gear_while_walking(self):
        frame = map_frame()
        frame[674:684, 195:205] = (230, 230, 230)
        frame[671:689, 211:214] = (80, 220, 220)
        self.run_map("击杀", frame, [frame] * 40)
        self.assertEqual(self.clicks.count("auto_start"), 1)

    def test_changed_target_or_unknown_count(self):
        for area in ((slice(671, 691), slice(22, 42)), (slice(671, 688), slice(74, 84))):
            with self.subTest(area=area):
                unknown = map_frame()
                unknown[area] = 0
                with self.assertRaisesRegex(SystemExit, "未恢复托管"):
                    self.run_map("击杀", unknown, [])
                self.assertEqual(self.clicks.count("hunt_gear"), 1)


if __name__ == "__main__":
    unittest.main()
