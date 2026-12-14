"""模拟器画面回放。所有设备操作都在本地替换。"""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import app
import claim_rewards as rewards
import weekly_mines as mines


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.device = SimpleNamespace(controller=object())
        self.stop = Mock()
        self.stop.wait.return_value = False
        state = dict(app.state, phase="running", watching="mines", started=0, logs=[], hits=0)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.multiple(app, state=state, stop_event=self.stop,
                                           requested=Mock(wait=Mock(return_value=False)),
                                           connect=Mock(return_value=self.device)))
        self.records = stack.enter_context(self.assertLogs("assistant", level="INFO"))

    def test_late_realm_after_mine(self):
        # 采完矿点开聊天，第一帧还在过渡，第二帧才出现界域标题。
        frames = iter(["realm", "transition", "realm"])
        scan = Mock(side_effect=["link", None, rewards.Stopped()])
        with patch.multiple(
            mines, capture=lambda _: next(frames, "realm"), OcrEngine=Mock(),
            in_channel=lambda _, f, c: f == c, on_map=lambda _, f: f == "map",
            recognize=Mock(return_value=SimpleNamespace(hit=False, box=None)),
            scroll_realm=lambda _, f, e: f, slime_target=Mock(return_value=None),
            tap=Mock(), find_share=scan, follow_share=Mock(return_value=("map", "")),
            collect_mine=Mock(return_value=("map", "已点击矿石，未确认采集结果")),
        ):
            app.run_task(None, "free", "mines", ["realm", "guild", "private"])
        self.assertEqual(scan.call_count, 3, app.state["logs"])
        self.assertEqual(app.state["phase"], "stopped")
        self.assertEqual(app.state["hits"], 1)
        mines_call = scan.call_args.args
        self.assertEqual(mines_call[1:3], ("realm", "realm"))
        app.connect.assert_called_once()
        self.assertIn("频道定位失败", str(self.records.output))
        self.assertIn("恢复成功", str(self.records.output))

    def test_disconnect_keeps_count_and_channels(self):
        channels = ["realm", "private"]
        def watch(tasker, report, stop, selected, count):
            self.assertEqual(selected, channels)
            if count == 0:
                report("mines", "running", 4, "已点击分享")
                raise ConnectionError("截图失败")
            report("mines", "monitoring", count, "已回到界域")
            raise rewards.Stopped()
        with patch.object(mines, "watch_mines", side_effect=watch):
            app.run_task(None, "free", "mines", channels)
        self.assertEqual(app.connect.call_count, 2)
        self.assertEqual(app.state["hits"], 4)
        self.assertEqual(app.state["phase"], "stopped")

    def test_exhausted(self):
        app.connect.side_effect = ConnectionError("模拟器离线")
        self.assertIsNone(app.run_task(None, "free", "mines", ["realm"]))
        self.assertEqual(app.connect.call_count, 4)
        self.assertEqual([c.args[0] for c in self.stop.wait.call_args_list if c.args[0]], [2, 5, 10])
        self.assertIn("连续 3 次恢复失败", app.state["error"])
        self.assertEqual(app.state["recovery"], 0)

    def test_unknown_screen_only_observed(self):
        with patch.multiple(
            mines, capture=Mock(return_value="unknown"), OcrEngine=Mock(),
            in_channel=Mock(return_value=False), on_map=Mock(return_value=False),
            recognize=Mock(return_value=SimpleNamespace(hit=False, box=None)),
            tap=Mock(), slime_target=Mock(return_value=None),
        ):
            app.run_task(None, "free", "mines", ["realm"])
            mines.tap.assert_not_called()
            self.assertEqual(mines.capture.call_count, 4)
        app.connect.assert_called_once()
        self.assertIn("连续 3 次恢复失败", app.state["error"])

    def test_stop_during_delay(self):
        app.connect.side_effect = ConnectionError("模拟器离线")
        self.stop.wait.side_effect = lambda duration: duration > 0
        app.run_task(None, "free", "mines", ["realm"])
        app.connect.assert_called_once()
        self.assertEqual(app.state["phase"], "stopped")

    def test_no_replay_of_commission(self):
        with patch.object(rewards, "run", side_effect=ConnectionError("提交后断开")) as run:
            app.run_task(["commission"], "all", "", None)
        run.assert_called_once()
        self.assertEqual(app.state["phase"], "error")

    def test_no_replay_of_gold_after_disconnect(self):
        with patch.object(app.gold_mining, "run", side_effect=ConnectionError("托管后断开")) as run:
            app.run_task(None, "free", "gold", None)
        run.assert_called_once()
        app.connect.assert_called_once()
        self.assertEqual(app.state["phase"], "error")

    def test_weekly_ore_after_slime(self):
        # 寻路中遇到奇遇时重新定位，已经收到采集奖励则不能再点一次。
        for rewarded in (False, True):
            now = 0
            targets = []
            def tick(stop, delay=0):
                nonlocal now
                now += delay

            def message(_, frame, clicked):
                if clicked and (frame == "reward" or (frame == "slime" and rewarded)):
                    return "点击矿石后已检测到奖励"
                return ""

            def capture(_):
                if not targets:
                    return "before"
                if not fight.called:
                    return "slime"
                return "after" if len(targets) == 1 else "reward"

            fight = Mock(return_value="after")
            with self.subTest(rewarded=rewarded), patch.multiple(
                mines, monotonic=lambda: now, check_stop=tick, capture=capture,
                on_map=Mock(return_value=True), slime_target=lambda t, f: f == "slime",
                fight_slime=fight, mine_message=message, ore_target=lambda t, f: f,
                tap=lambda t, target, e, delay: targets.append(target),
            ):
                _, result = mines.collect_mine(self.device, None, "before", self.stop, Mock())
                self.assertEqual(result, "点击矿石后已检测到奖励")
                self.assertEqual(targets, ["before"] if rewarded else ["before", "after"])
                fight.assert_called_once()

    def test_foreground_change_stops(self):
        with patch.object(mines, "watch_mines", side_effect=SystemExit("前台已切换")) as watch:
            app.run_task(None, "free", "mines", ["realm"])
        watch.assert_called_once()
        app.connect.assert_called_once()
        self.assertEqual(app.state["error"], "前台已切换")

    def test_idle_reconnect(self):
        app.state.update(phase="idle", watching="", started=None)
        with patch.object(app, "capture", return_value="map"), patch.object(
            rewards, "watch_slimes", side_effect=[ConnectionError("ADB 离线"), rewards.Stopped()]
        ) as watch:
            with self.assertRaises(rewards.Stopped):
                app.watch_idle(self.device)
        self.assertEqual(watch.call_count, 2)
        app.connect.assert_called_once()
        self.assertEqual(app.state["recovery"], 0)


if __name__ == "__main__":
    unittest.main()
