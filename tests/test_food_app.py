"""离线验证每日采集食材的控制台接口，不启动 HTTP 服务或连接 MuMu。"""

import json
import unittest
from email.message import Message
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import app


def post(data, path="/api/food", origin=app.URL):
    body = json.dumps(data).encode()
    headers = Message()
    headers["Origin"] = origin
    headers["Host"] = app.URL.split("//")[1]
    headers["Content-Type"] = "application/json"
    headers["Content-Length"] = str(len(body))
    replies = []
    request = SimpleNamespace(path=path, headers=headers, rfile=BytesIO(body),
                              reply=lambda data, status=200: replies.append(status))
    app.Handler.do_POST(request)
    status, = replies
    return status


class FoodAppTest(unittest.TestCase):
    def setUp(self):
        state = dict(app.state, phase="idle", slime_status="watching", logs=[], results={},
                     food_total=72, food_scanned=53, hits=4, food_last="2026-12-13 14:20:15")
        mocked = patch.multiple(app, state=state, stop_event=Event(), requested=Event(), connect=Mock())
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_only_local_ignis_request_when_idle(self):
        for invalid in (None, [], {}, {"map": "other"}, {"map": "ignis", "use_stamina": True}):
            self.assertEqual(post(invalid), 400)
        valid = {"map": "ignis"}
        self.assertEqual(post(valid, origin="https://example.org"), 403)
        for phase in app.BUSY:
            app.state["phase"] = phase
            self.assertEqual(post(valid), 409)
        app.state.update(phase="idle", slime_status="fighting")
        self.assertEqual(post(valid), 409)
        self.assertFalse(app.requested.is_set())

    def test_scan_progress_is_separate_from_collections(self):
        self.assertEqual(post({"map": "ignis"}), 200)
        self.assertEqual(app.state["food_loops"], 1)
        self.assertTrue(app.requested.is_set())
        self.assertEqual(app.state["watching"], "food")
        self.assertEqual(app.state["food_map"], "ignis")
        self.assertEqual([app.state[k] for k in ("food_total", "food_scanned", "hits")], [0, 0, 0])
        self.assertEqual(app.state["food_last"], "2026-12-13 14:20:15")

        def collect(tasker, report, stop, *, loops):
            self.assertEqual(loops, 1)
            report("food", "planned", 50, "开始扫描")
            report("food", "scanned", 9, "")
            report("food", "collected", 1, "已采集食材")
            report("food", "scanned", 50, "")
            report("food", "done", 1, "扫描结束")

        with patch.object(app.daily_food, "run", side_effect=collect), patch.object(
            app.daily_food, "last_time", return_value="2026-12-14 15:31:28"
        ) as last:
            app.run_task(None, "free", "food", None)
        last.assert_called_once()
        self.assertEqual(app.state["phase"], "done")
        self.assertEqual([app.state[k] for k in ("food_total", "food_scanned", "hits")], [50, 50, 1])
        self.assertEqual(app.state["food_last"], "2026-12-14 15:31:28")
        self.assertEqual([row["message"] for row in app.state["logs"]], ["开始扫描", "已采集食材", "扫描结束"])

    def test_loop_count_must_be_an_integer_in_range(self):
        for loops in (None, False, True, 0, -1, 1000, "2", 2.5, [], {}):
            with self.subTest(loops=loops):
                self.assertEqual(post({"map": "ignis", "loops": loops}), 400)
                self.assertFalse(app.requested.is_set())
        self.assertEqual(post({"map": "ignis", "loops": 999}), 200)
        with patch.object(app.daily_food, "run") as run:
            app.run_task(None, "free", "food", None)
        self.assertEqual(run.call_args.kwargs, {"loops": 999})
        self.assertEqual(post({"map": "ignis"}), 200)
        self.assertEqual(app.state["food_loops"], 1)

    def test_next_loop_resets_only_the_view_progress(self):
        self.assertEqual(post({"map": "ignis", "loops": 3}), 200)
        started = app.state["started"]
        app.report("food", "planned", 100, "准备就绪")
        app.report("food", "running", 4, "已采集")
        app.report("food", "scanned", 95, "")
        app.report("food", "loop", 2, "第 2/3 轮")
        self.assertEqual([app.state[key] for key in
                          ("food_loop", "food_loops", "food_scanned", "food_total", "hits", "started")],
                         [2, 3, 0, 100, 4, started])

    def test_stop_prevents_further_actions(self):
        self.assertEqual(post({"map": "ignis"}), 200)
        self.assertEqual(post({}, "/api/stop"), 200)
        self.assertTrue(app.stop_event.is_set())
        with self.assertLogs("assistant", level="WARNING"):
            app.run_task(None, "free", "food", None)
        app.connect.assert_not_called()
        self.assertEqual(app.state["phase"], "stopped")
        self.assertIn("食材", app.state["error"])

    def test_no_replay_after_disconnect_or_foreground_change(self):
        for error in (ConnectionError("截图失败"), SystemExit("游戏不在前台")):
            with self.subTest(error=error), patch.object(app.daily_food, "run", side_effect=error) as run:
                app.start(watching="food")
                with self.assertLogs("assistant", level="ERROR"):
                    app.run_task(None, "free", "food", None)
                run.assert_called_once()
                self.assertEqual(app.state["phase"], "error")
                self.assertEqual(app.state["error"], str(error))
