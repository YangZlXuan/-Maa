"""用模拟地图、体力和时间回放金矿流程，所有点击均在本地替换。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import claim_rewards as rewards
import gold_mining as gold
import weekly_mines as mines


class GoldTest(unittest.TestCase):
    def setUp(self):
        self.tasker = SimpleNamespace(controller=None)
        self.stop = Mock(wait=Mock(return_value=False))
        self.report = Mock()

    def play(self, frames, initial=250, regenerated=0):
        # 负值表示该帧出现史莱姆，战后返回同一体力的地图。
        now = 0

        def wait(delay):
            nonlocal now
            now += delay
            return False

        self.stop.wait.side_effect = wait
        self.fight = Mock(side_effect=lambda _, target, *_args: -target)
        self.start = Mock(side_effect=lambda t, e, f, s, remaining=None: (remaining or initial // 5, f))
        self.bonus = Mock(side_effect=lambda t, e, f, *_args: f + regenerated)
        with patch.multiple(
            gold, monotonic=lambda: now, OcrEngine=Mock(), enter_map=Mock(return_value=initial),
            slime_target=lambda t, f: f if f is not None and f < 0 else None,
            fight_slime=self.fight, stamina=lambda e, f: f, gold_gear=Mock(return_value=True),
            auto_running=Mock(return_value=False), start_batch=self.start,
            collect_bonus=self.bonus, capture=Mock(side_effect=frames),
        ):
            gold.run(self.tasker, self.report, self.stop)
        self.assertEqual(self.report.call_args.args[1], "done")

    def test_restart_remaining_after_slime(self):
        self.play([205, -201] + [201] * 25 + [1] * 25)
        self.assertEqual(self.start.call_count, 2)
        self.assertEqual(self.start.call_args.args[-1], 40)
        self.assertEqual(self.bonus.call_count, 2)
        self.assertEqual(self.report.call_args.args[2], 50)

    def test_unreadable_frames_do_not_start_observation(self):
        self.play([-201] + [None] * 26 + [201] * 4 + [196] * 28 + [1] * 25)
        self.start.assert_called_once()
        self.fight.assert_called_once()

    def test_recovery_keeps_original_limit_even_if_stamina_refills(self):
        self.play([205, -201] + [201] * 25 + [6] * 25, regenerated=5)
        self.assertEqual(self.start.call_args.args[-1], 40)
        self.assertEqual(self.report.call_args.args[2], 50)

    def test_last_ore_triggers_slime(self):
        self.play([8, 3, -3] + [3] * 25, initial=43)
        self.start.assert_called_once()
        self.fight.assert_called_once()
        self.bonus.assert_called_once()
        self.assertEqual(self.report.call_args.args[2], 8)

    def test_low_stamina(self):
        self.play([], initial=4)
        self.start.assert_not_called()

    def test_ocr_and_cost_must_agree(self):
        frame = np.zeros((960, 540, 3), dtype=np.uint8)
        for energy, count in (("245/250", "50/50"), ("250/245", "50/50"), ("?", "50/50")):
            with self.subTest(energy=energy), patch.object(gold, "read_text", side_effect=[energy, count]):
                with self.assertRaises(SystemExit):
                    gold.selection(None, frame)
        with patch.object(gold, "read_text", side_effect=["250/250", "采集次数50/50"]):
            self.assertEqual(gold.selection(None, frame), (50, 50, 250))

    def test_regenerated_stamina_is_excluded(self):
        with patch.multiple(
            gold, gold_gear=Mock(return_value="gear"), auto_running=Mock(return_value=False),
            capture=Mock(), tap=Mock(),
            button=lambda _t, _f, name, _roi: name,
            selection=Mock(side_effect=[(41, 41, 205), (40, 41, 205)]),
        ):
            self.assertEqual(gold.start_batch(self.tasker, None, None, self.stop, 40), (40, 205))
            self.assertEqual([c.args[1] for c in gold.tap.call_args_list],
                             ["gear", "gold_max", "gold_minus", "auto_start"])

    def test_no_start_while_gear_is_running(self):
        with patch.multiple(gold, gold_gear=Mock(return_value="gear"),
                            auto_running=Mock(return_value=True), tap=Mock()):
            with self.assertRaisesRegex(SystemExit, "未重复启动"):
                gold.start_batch(self.tasker, None, None, self.stop, 10)
            gold.tap.assert_not_called()

    def test_user_stop_prevents_restart(self):
        self.stop.wait.side_effect = rewards.Stopped()
        with patch.multiple(gold, OcrEngine=Mock(), enter_map=Mock(return_value=50),
                            stamina=Mock(return_value=50), slime_target=Mock(return_value=None),
                            start_batch=Mock(return_value=(10, 50))):
            with self.assertRaises(rewards.Stopped):
                gold.run(self.tasker, self.report, self.stop)
            gold.start_batch.assert_called_once()

    def test_bonus_only_selects_full_gold(self):
        frame = np.zeros((960, 540, 3), dtype=np.uint8)
        timer = SimpleNamespace(box=(321, 463, 10, 10))
        with patch.object(mines, "recognize", return_value=SimpleNamespace(filtered_results=[timer])):
            frame[514:517, 280:320] = (50, 219, 235)
            self.assertIsNone(mines.ore_target(None, frame, full_gold=True))
            frame[488:510, 280:310] = (45, 185, 243)
            self.assertIsNotNone(mines.ore_target(None, frame, full_gold=True))
            frame[514:517, 303:320] = 0
            self.assertIsNone(mines.ore_target(None, frame, full_gold=True))
            self.assertIsNotNone(mines.ore_target(None, frame))

    def test_bonus_does_not_repeat_on_unchanged_bar(self):
        target = SimpleNamespace(x=33, y=422, w=16, h=16)
        with patch.multiple(
            gold, on_map=Mock(return_value=True), slime_target=Mock(return_value=None),
            ore_target=Mock(return_value=target), tap=Mock(), capture=Mock(side_effect=["reward", "same"]),
            mine_message=Mock(return_value="点击矿石后已检测到奖励"),
        ):
            gold.collect_bonus(self.tasker, None, "map", self.report, self.stop, 50)
            gold.tap.assert_called_once()
