"""离线检查多开设备绑定、旧服务接入、命令路由与单开保护。"""

import json
import tempfile
import unittest
from email.message import Message
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import app
import check_mumu
import daily_food
import multi

FIRST = {"index": 0, "name": "主设备", "device": "127.0.0.1:16384"}
SECOND = {"index": 1, "name": "副设备", "device": "127.0.0.1:16416"}


class BindingTest(unittest.TestCase):
    def test_device_bound_before_initial_status_and_every_capture(self):
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(
            app, WEB=Path(tmp) / "web", DIAGNOSTICS=None, ADDRESS=None, URL=None, state=dict(app.state)
        ), patch.object(check_mumu, "DEVICE", FIRST["device"]), patch.object(daily_food, "HISTORY", None):
            app.configure_instance(0, FIRST["device"])
            self.assertEqual(app.ADDRESS, check_mumu.DEFAULT_ADDRESS)
            daily_food.record("主设备时间", "冰块", "冰冻海虾", None)
            self.assertEqual(daily_food.HISTORY, Path(tmp) / "logs/food.csv")
            app.configure_instance(1, SECOND["device"])
            self.assertEqual(app.state["food_last"], "")
            self.assertEqual(app.state["device"], SECOND["device"])
            self.assertEqual(app.URL, "http://127.0.0.1:17636")
            self.assertEqual(app.DIAGNOSTICS, Path(tmp) / "logs/mumu-1/diagnostics.log")
            daily_food.record("副设备时间", "红花", "火龙果", None)
            self.assertEqual(daily_food.last_time(), "副设备时间")

            with patch.multiple(check_mumu, Tasker=Mock(), Resource=Mock(), AdbController=Mock()), patch(
                "check_mumu.subprocess.check_output", return_value=" com.leiting.zjcs/Activity"
            ) as adb:
                check_mumu.connect()
                self.assertEqual(check_mumu.AdbController.call_args.args[1], SECOND["device"])
                controller = Mock()
                controller.post_screencap.return_value.wait.return_value.get.return_value.shape = (960, 540, 3)
                check_mumu.capture(controller)
                self.assertEqual(adb.call_args.args[0][1:3], ["-s", SECOND["device"]])
            app.configure_instance(0, FIRST["device"])
            self.assertEqual(app.state["food_last"], "主设备时间")

    def test_duplicate_server_or_clicking_cli_cannot_take_same_port(self):
        with app.LocalServer(("127.0.0.1", 0), app.Handler) as server:
            with self.assertRaises(OSError):
                app.LocalServer(server.server_address, app.Handler)
            with patch.object(check_mumu, "DEFAULT_ADDRESS", server.server_address):
                with self.assertRaises(SystemExit), check_mumu.single_input():
                    self.fail("不能同时操作同一台设备")


class ManagerTest(unittest.TestCase):
    def setUp(self):
        discovery = patch.object(multi, "discover", return_value=[FIRST, SECOND])
        self.discover = discovery.start()
        self.addCleanup(discovery.stop)
        self.manager = multi.Manager()
        self.manager.launch = Mock()

    def test_attach_legacy_worker_does_not_recheck_or_interrupt(self):
        state = {"device": FIRST["device"], "phase": "running", "watching": "food", "logs": []}
        with patch.object(multi, "worker_request", return_value=state) as request:
            self.manager.control(0, "connect", {"device": FIRST["device"]})
            request.assert_called_once_with(FIRST)
            self.manager.launch.assert_not_called()

    def test_double_connect_reuses_worker(self):
        with patch.object(multi, "worker_request", side_effect=[None, {"phase": "checking"}]):
            for _ in range(2):
                self.manager.control(1, "connect", {"device": SECOND["device"]})
            self.manager.launch.assert_called_once_with(SECOND)

    def test_stale_device_and_unknown_index_do_not_send_commands(self):
        with patch.object(multi, "worker_request") as request:
            for index in (0, 8):
                with self.assertRaises(RuntimeError):
                    self.manager.control(index, "stop", {"device": SECOND["device"], "data": {}})
            self.discover.return_value = [FIRST, dict(SECOND, device="127.0.0.1:16448")]
            with self.assertRaises(RuntimeError):
                self.manager.control(1, "food", {"device": SECOND["device"], "data": {"map": "ignis"}})
            request.assert_not_called()

    def test_stop_only_routes_to_selected_worker_even_when_discovery_fails(self):
        self.discover.side_effect = RuntimeError("查询失败")
        self.manager.refresh()
        self.assertTrue(self.manager.error)
        with patch.object(multi, "worker_request", return_value={"ok": True}) as request:
            self.manager.control(1, "stop", {"device": SECOND["device"], "data": {}})
            self.assertEqual(request.call_args_list, [call(SECOND), call(SECOND, "stop", {})])

    def test_status_rejects_port_owned_by_other_device(self):
        with patch.object(multi, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(dict(device=FIRST["device"], logs=[1, 2])).encode()
            first = multi.describe(FIRST)
            second = multi.describe(SECOND)
            self.assertEqual(first["state"]["logs"], [2])
            self.assertIsNone(second["state"])
            self.assertIn("不一致", second["error"])

    def test_worker_address_and_origin_are_fixed(self):
        with patch.object(multi, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"ok":true}'
            multi.worker_request(SECOND, "mines", {"channels": ["realm"]})
            self.assertEqual(client.call_args.args, ("127.0.0.1", 17636))
            method, path, data, headers = client.return_value.request.call_args.args
            self.assertEqual((method, path), ("POST", "/api/mines"))
            self.assertEqual(json.loads(data), {"channels": ["realm"]})
            self.assertEqual(headers["Origin"], "http://127.0.0.1:17636")
            self.assertEqual(headers["X-MuMu-Device"], SECOND["device"])

    def test_manager_accepts_only_local_known_commands(self):
        body = json.dumps({"device": SECOND["device"], "data": {}}).encode()
        for path, origin, code in (("/api/1/start", "https://example.org", 403),
                                   ("/api/1/clear", multi.URL, 404),
                                   ("/api/1/stop", multi.URL, 200)):
            with self.subTest(path=path):
                headers = Message()
                headers["Content-Type"] = "application/json"
                headers["Content-Length"] = str(len(body))
                headers["Origin"] = origin
                headers["Host"] = multi.URL.split("//")[1]
                server = Mock()
                req = SimpleNamespace(headers=headers, rfile=BytesIO(body), path=path,
                                      server=server)
                replies = []
                req.reply = lambda data, status=200: replies.append(status)
                multi.MultiHandler.do_POST(req)
                self.assertEqual(replies, [code])
                self.assertEqual(server.manager.control.called, code == 200)
