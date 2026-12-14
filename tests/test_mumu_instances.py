"""只回放管理器输出，不启动模拟器。"""

import json
import subprocess
import unittest
from unittest.mock import patch

from mumu_instances import discover


def instance(index, port, **changes):
    return dict({
        "index": str(index), "name": f"安卓设备 {index}", "adb_host_ip": "127.0.0.1",
        "adb_port": port, "is_process_started": True, "is_android_started": True,
    }, **changes)


class DiscoveryTest(unittest.TestCase):
    def read(self, data):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        with patch("mumu_instances.subprocess.check_output", return_value=raw) as run:
            devices = discover()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][1:], ["info", "-v", "all"])
            return devices

    def test_running_instances_sorted_and_isolated(self):
        data = {"10": instance(10, 16704), "2": instance(2, 16448), "0": instance(0, 16384)}
        self.assertEqual(self.read(data), [
            {"index": 0, "name": "安卓设备 0", "device": "127.0.0.1:16384"},
            {"index": 2, "name": "安卓设备 2", "device": "127.0.0.1:16448"},
            {"index": 10, "name": "安卓设备 10", "device": "127.0.0.1:16704"},
        ])
        self.assertEqual(self.read({}), [])

    def test_inactive_and_invalid_addresses_are_ignored(self):
        self.assertEqual(self.read({
            "0": instance(0, 16384, is_android_started=False),
            "1": instance(1, 16416, is_process_started=False),
            "2": instance(2, 16448, adb_host_ip="192.168.0.2"),
            "3": instance(3, 0), "4": instance(4, 65536), "5": instance(5, None),
            "6": instance(6, True), "7": None,
        }), [])

    def test_duplicate_ports_and_mismatched_indices_cannot_start_two_workers(self):
        self.assertEqual(self.read({
            "1": instance(1, 16384), "0": instance(0, 16384), "2": instance(0, 16448),
        }), [{"index": 0, "name": "安卓设备 0", "device": "127.0.0.1:16384"}])

    def test_malformed_output_and_command_failures(self):
        for raw in (b"not json", b"[]", b'{"error": 1}', b"\xff"):
            with self.subTest(raw=raw), patch("mumu_instances.subprocess.check_output", return_value=raw):
                with self.assertRaises(RuntimeError):
                    discover()
        for error, text in ((FileNotFoundError(), "路径"), (subprocess.TimeoutExpired("info", 5), "超时"),
                            (subprocess.CalledProcessError(9, "info"), "退出码 9")):
            with self.subTest(error=error), patch("mumu_instances.subprocess.check_output", side_effect=error):
                with self.assertRaisesRegex(RuntimeError, text):
                    discover()
