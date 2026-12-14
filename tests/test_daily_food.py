"""食材路线、奖励和奇遇回放，测试不会向模拟器发送输入。"""

import csv
import tempfile
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

import claim_rewards as rewards
import daily_food as food
import ignis_map as world


class MapTest(unittest.TestCase):
    def test_map_when_both_corner_buttons_are_covered(self):
        visible = {"ignis_apple", "ignis_flag"}
        with patch.object(rewards, "recognize", side_effect=lambda t, f, name, *args: SimpleNamespace(hit=name in visible)):
            self.assertTrue(rewards.on_map(None, None))
            for name in ("ignis_apple", "ignis_flag"):
                visible.remove(name)
                self.assertFalse(rewards.on_map(None, None))
                visible.add(name)

    def test_route_bounds_and_turns(self):
        route = world.scan_route(world.atlas_image())
        self.assertEqual(len(set(route)), len(route))
        self.assertGreater(len(route), 100)
        self.assertTrue(all(100 <= x < 2692 and 306 <= y < 1739 for x, y in route))
        self.assertEqual([y for x, y in route], sorted(y for x, y in route))
        self.assertTrue(any(x < 600 for x, y in route))
        self.assertTrue(any(x > 2300 and y < 900 for x, y in route))
        self.assertTrue(any(x > 2300 and y > 1200 for x, y in route))
        for (x, y), (nx, ny) in zip(route, route[1:]):
            if y == ny:
                self.assertEqual(nx > x, (y - route[0][1]) // 40 % 2 == 0)

    def test_viewport_is_not_player_position(self):
        atlas = world.atlas_image()
        frame = np.zeros((960, 540, 3), np.uint8)
        for x, y in ((556, 1311), (1460, 770), (1652, 1290)):
            for small in (True, False):
                w, h = (222, 282) if small else (148, 188)
                frame[198:762, 48:492] = cv2.resize(atlas[y-h:y+h, x-w:x+w], (444, 564))
                self.assertEqual(world.camera(atlas, frame, small), (x, y))
        with self.assertRaises(SystemExit):
            world.camera(atlas, np.zeros_like(frame))

    def test_avoid_portal_and_controls(self):
        screen = np.full((960, 540, 3), (79, 61, 118), np.uint8)
        screen[464:505, 255:296] = (255, 170, 0)
        col, offset = world.focus_column(screen, 249, 511, True)
        self.assertNotEqual(col, 249)
        self.assertEqual(col, 249 + offset * 32)
        self.assertTrue(68 <= col <= 471)

    def test_pan_at_default_scale_when_avatar_covers_zoom_track(self):
        atlas = world.atlas_image()
        device = SimpleNamespace(controller=None)

        def overview_frame(x, y, avatar_y):
            frame = np.zeros((960, 540, 3), np.uint8)
            frame[198:762, 48:492] = cv2.resize(atlas[y-188:y+188, x-148:x+148], (444, 564))
            cv2.circle(frame, (503, avatar_y), 24, (110, 225, 255), -1)
            return frame

        # 实机第 231、234 处分别遮挡了滑轨终点和起点。
        for x, avatar_y, target in ((1204, 834, (980, 690)), (909, 697, (660, 730))):
            with self.subTest(target=target):
                normal = overview_frame(x, 690, avatar_y)
                moved = overview_frame(*target, avatar_y)
                with patch.multiple(world, on_map=Mock(return_value=True), overview=Mock(return_value=True),
                                    tap=Mock(), capture=Mock(return_value=normal), close_overview=Mock(),
                                    recognize=Mock(return_value=SimpleNamespace(hit=False)),
                                    swipe=Mock(return_value=moved), focus_column=Mock(return_value=None)):
                    world.locate(device, atlas, normal, target, Event())
                    world.swipe.assert_called_once()
                    start, end = world.swipe.call_args.args[2:4]
                    self.assertLess(max(start[0], end[0]), 490)
                    self.assertEqual(world.focus_column.call_args.args[1:], (270, 480))

    def test_no_click_if_pan_does_not_move_toward_target(self):
        frame = object()
        with patch.multiple(world, on_map=Mock(return_value=True), overview=Mock(return_value=True),
                            tap=Mock(), capture=Mock(return_value=frame), swipe=Mock(return_value=frame),
                            camera=Mock(return_value=(1204, 690)), focus_column=Mock()):
            with self.assertRaisesRegex(SystemExit, "未向目标区域移动"):
                world.locate(SimpleNamespace(controller=None), None, frame, (980, 690), Event())
            world.swipe.assert_called_once()
            world.focus_column.assert_not_called()
            world.tap.assert_called_once()  # 只点开总览

    def test_dismiss_only_recognized_teleport(self):
        with patch.multiple(world, recognize=Mock(return_value=SimpleNamespace(hit=False)),
                            capture=Mock(return_value="overview"), overview=Mock(return_value=True),
                            tap=Mock(), check_stop=Mock()):
            self.assertIsNone(world.dismiss_teleport(None, "unknown", Event()))
            world.tap.assert_not_called()
            world.recognize.return_value.hit = True
            self.assertEqual(world.dismiss_teleport(SimpleNamespace(controller=None), "palace", Event()), "overview")
            world.tap.assert_called_once()
            self.assertGreater(world.tap.call_args.args[1].y, 800)


class GatherTest(unittest.TestCase):
    def setUp(self):
        self.history = tempfile.TemporaryDirectory()
        self.addCleanup(self.history.cleanup)
        history = patch.object(food, "HISTORY", Path(self.history.name) / "food.csv")
        history.start()
        self.addCleanup(history.stop)
        self.device = SimpleNamespace(controller=None)
        self.report = Mock()

    def gather(self, text, slime=False, coords=(180, 128), kind="冰冻海虾"):
        frame = np.zeros((960, 540, 3), np.uint8)
        with patch.multiple(food, capture=Mock(return_value=frame), tap=Mock(), on_map=Mock(return_value=True),
                            position=Mock(return_value=coords), read_text=Mock(return_value=text),
                            slime_target=Mock(return_value=slime), fight_slime=Mock(),
                            check_stop=Mock()):
            value = food.gather(self.device, None, kind, "box", Event(), self.report, 0)
            self.assertEqual(food.fight_slime.call_count, int(slime))
            return value

    def test_only_confirmed_drop_saved(self):
        self.assertEqual(self.gather("已被其他玩家采集"), (0, "失效"))
        self.assertEqual(self.gather("今日采集次数已达上限"), (0, "上限"))
        self.assertEqual(food.last_time(), "")
        self.assertEqual(self.gather("0冰冻海虾x2一丫", slime=True), (1, "已采集"))
        with food.HISTORY.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1], [food.last_time(), "伊格尼斯", "冰冻海虾", "冰冻海虾 ×2", "180", "128"])
        self.report.assert_any_call("food", "running", 0, "发现冰冻海虾，等待角色寻路和采集。")
        self.assertRegex(food.last_time(), r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")

    def test_dragon_fruit_notice_and_reward(self):
        for text, expected in (("汁火龙果×2", "多汁火龙果 ×2"),
                               ("多汁火龙果x2", "多汁火龙果 ×2"),
                               ("火龙果X4", "火龙果 ×4")):
            with self.subTest(text=text):
                self.gather(text, kind="火龙果", coords=(135, 50))
                self.report.assert_any_call("food", "running", 0, "发现火龙果，等待角色寻路和采集。")
                self.assertTrue(self.report.call_args.args[3].endswith(f"伊格尼斯(135,50)，已采集{expected}。"))
                with food.HISTORY.open(encoding="utf-8-sig", newline="") as file:
                    self.assertEqual(list(csv.reader(file))[-1][2:4], ["火龙果", expected])

    def test_slime_without_reward_does_not_invent_record(self):
        self.assertEqual(self.gather("伊格尼斯", slime=True), (0, "奇遇"))
        self.assertFalse(food.HISTORY.exists())

    def test_obstructed_view_cannot_count_or_interrupt_next_view(self):
        with patch.multiple(world, enter=Mock(return_value="map"), atlas_image=Mock(),
                            scan_route=Mock(return_value=[(1416, 388), (1428, 410)]),
                            next_view=Mock(side_effect=[None, "map"])), patch.multiple(
            food, OcrEngine=Mock(), on_map=Mock(return_value=True), capture=Mock(return_value="map"),
            slime_target=Mock(return_value=False), gather=Mock(), targets=Mock(return_value=[]),
        ):
            food.run(self.device, self.report, Event())
            food.gather.assert_not_called()
            food.targets.assert_called_once()
            self.assertIsNone(world.next_view.call_args.args[3])
            self.assertEqual(self.report.call_args.args[:3], ("food", "done", 0))
            self.assertIn("跳过 1", self.report.call_args.args[3])

    def test_resume_by_relocating_after_collection(self):
        with patch.multiple(world, enter=Mock(return_value="map"), atlas_image=Mock(),
                            scan_route=Mock(return_value=[(1460, 770), (1492, 770)]),
                            next_view=Mock(return_value="map")), patch.multiple(
            food, OcrEngine=Mock(), on_map=Mock(return_value=True), capture=Mock(return_value="map"),
            slime_target=Mock(return_value=False), gather=Mock(return_value=(1, "已采集")),
            targets=Mock(side_effect=[[("火龙果", "box")], []]),
        ):
            food.run(self.device, self.report, Event())
            food.gather.assert_called_once()
            self.assertIsNone(world.next_view.call_args.args[3])
            self.assertEqual(world.next_view.call_args.args[4], (1492, 770))
            self.assertEqual(self.report.call_args.args[:3], ("food", "done", 1))

    def test_continue_after_skipped_views(self):
        route = world.scan_route(world.atlas_image())[:231]
        with patch.multiple(world, enter=Mock(return_value="map"), scan_route=Mock(return_value=route),
                            next_view=Mock(return_value="map")), patch.multiple(
            food, OcrEngine=Mock(), on_map=Mock(return_value=True), slime_target=Mock(return_value=None),
            targets=Mock(return_value=[]),
        ):
            food.run(self.device, self.report, Event(), scanned=227, skipped=3)
            world.next_view.assert_called_once()
            self.assertEqual(world.next_view.call_args.args[3:5], (None, route[230]))
            self.report.assert_any_call("food", "scanned", 227, "")
            self.report.assert_any_call("food", "scanned", 228, "")
            self.assertIn("跳过 3", self.report.call_args.args[3])


class FoodLoopTest(unittest.TestCase):
    def setUp(self):
        self.device = SimpleNamespace(controller=None)
        self.stop = Event()
        self.report = Mock()
        self.route = [(100, 410), (132, 410)]
        world_patch = patch.multiple(world, enter=Mock(return_value="map"), atlas_image=Mock(),
                                     scan_route=Mock(return_value=self.route), next_view=Mock(return_value="map"))
        food_patch = patch.multiple(food, OcrEngine=Mock(), on_map=Mock(return_value=True),
                                    capture=Mock(return_value="map"), slime_target=Mock(return_value=None),
                                    targets=Mock(return_value=[]), gather=Mock())
        for setting in (world_patch, food_patch):
            setting.start()
            self.addCleanup(setting.stop)

    def test_resume_applies_only_to_first_loop_and_collections_accumulate(self):
        food.targets.side_effect = [[("火龙果", "box")], [("冰冻海虾", "box")], []]
        food.gather.side_effect = [(1, "已采集"), (2, "已采集")]
        food.run(self.device, self.report, self.stop, loops=2, skipped=1)
        world.enter.assert_called_once()
        visits = [c.args[4] for c in world.next_view.call_args_list]
        self.assertEqual(visits, [self.route[1], *self.route])
        self.assertIsNone(world.next_view.call_args_list[1].args[3])
        self.assertEqual([c.args[-1] for c in food.gather.call_args_list], [0, 1])
        scans = [c.args[2] for c in self.report.call_args_list if c.args[1] == "scanned"]
        self.assertEqual(scans, [0, 1, 1, 2])
        self.assertEqual(self.report.call_args.args[:3], ("food", "done", 2))

    def test_full_999_passes(self):
        food.run(self.device, self.report, self.stop, loops=999)
        self.assertEqual(world.next_view.call_count, 999 * len(self.route))
        self.assertEqual([c.args[2] for c in self.report.call_args_list if c.args[1] == "loop"],
                         list(range(1, 1000)))
        self.assertEqual(self.report.call_args.args[1], "done")

    def test_limit_skips_known_kinds_across_loops_and_ends_the_task(self):
        food.targets.side_effect = [[("冰冻海虾", "a")], [("蓝花", "b")],
                                    [("冰冻海虾", "a"), ("火龙果", "c")]]
        food.gather.return_value = (0, "上限")
        food.run(self.device, self.report, self.stop, loops=999)
        self.assertEqual([c.args[2] for c in food.gather.call_args_list], ["冰冻海虾", "蓝花", "火龙果"])
        self.assertEqual(world.next_view.call_count, 3)
        self.assertIn("上限", self.report.call_args.args[3])

    def test_stop_at_loop_boundary_does_not_start_another_loop(self):
        def stop_on_last(page, status, count, message):
            if status == "scanned" and count == len(self.route):
                self.stop.set()

        with self.assertRaises(rewards.Stopped):
            food.run(self.device, stop_on_last, self.stop, loops=999)
        self.assertEqual(world.next_view.call_count, len(self.route))
        food.capture.assert_not_called()
