"""界域底部可见性与按需滚动，不连接模拟器。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import claim_rewards as rewards
import weekly_mines as mines


class RealmScrollTest(unittest.TestCase):
    def setUp(self):
        self.device = SimpleNamespace(controller=Mock())
        self.stop = Mock(wait=Mock(return_value=False))
        self.clean = np.full((960, 540, 3), 48, np.uint8)
        self.clean[846:848, 165:392] = 92  # 完整气泡的下沿
        self.clean[881:883] = 200  # 输入区边线
        self.unread = SimpleNamespace(hit=False)
        self.mocks = patch.multiple(
            mines, in_channel=Mock(return_value=True), recognize=Mock(return_value=self.unread),
            capture=Mock(return_value=self.clean),
        )
        self.mocks.start()
        self.addCleanup(self.mocks.stop)

    def scroll(self, frame):
        return mines.scroll_realm(self.device, frame, self.stop)

    def test_new_message_banner_then_settled(self):
        self.unread.hit = True
        latest = self.scroll(self.clean)
        self.unread.hit = False
        for _ in range(10):
            latest = self.scroll(latest)
        self.device.controller.post_swipe.assert_called_once()
        self.assertEqual(mines.capture.call_count, 2)

    def test_game_auto_scroll_finishes_during_animation(self):
        transient = self.clean.copy()
        transient[837:853, 102:139:3] = 220
        self.assertIs(self.scroll(transient), self.clean)
        mines.capture.assert_called_once()
        self.device.controller.post_swipe.assert_not_called()

    def test_clipped_avatar_or_bubble(self):
        for xs in ((102, 115, 123, 139), (157, 494)):
            with self.subTest(xs=xs):
                frame = self.clean.copy()
                for x in xs:
                    frame[838:853, x:x+2] = 100
                self.device.controller.reset_mock()
                mines.capture.side_effect = [frame, self.clean]
                self.assertIs(self.scroll(frame), self.clean)
                self.device.controller.post_swipe.assert_called_once()

    def test_complete_messages_and_background_do_not_scroll(self):
        for i in range(10):
            frame = self.clean.copy()
            frame[808:837, 168:300:3] = 230 - i  # 新内容已完整显示
            frame[843:870, 337:380:4] = 116  # 延续到裁切线下的背景
            self.assertIs(self.scroll(frame), frame)
        self.device.controller.post_swipe.assert_not_called()
        mines.capture.assert_not_called()

    def test_no_timer_or_unconditional_scroll_after_patrol(self):
        # 时间跨过原先的八秒定时点与一分钟巡查点，回到界域后仍静止。
        times = iter([0, 0, 9, 40, 61, 61, 63])
        visits = []

        def scan(_, frame, channel, stop):
            visits.append(channel)
            if len(visits) == 6:
                raise rewards.Stopped()

        with patch.multiple(mines, OcrEngine=Mock(), monotonic=lambda: next(times),
                            open_channel=lambda t, f, c, e: f, find_share=scan,
                            slime_target=Mock(return_value=None)):
            with self.assertRaises(rewards.Stopped):
                mines.watch_mines(self.device, Mock(), self.stop, ["realm", "guild", "private"])
        self.assertEqual(visits, ["realm", "realm", "realm", "guild", "private", "realm"])
        self.device.controller.post_swipe.assert_not_called()

    def test_stop_and_other_channels_do_not_swipe(self):
        self.unread.hit = True
        self.stop.wait.return_value = True
        with self.assertRaises(rewards.Stopped):
            self.scroll(self.clean)
        mines.in_channel.return_value = False
        with self.assertRaises(mines.ChannelUnavailable):
            self.scroll(self.clean)
        self.device.controller.post_swipe.assert_not_called()
