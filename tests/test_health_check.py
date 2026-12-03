"""
woldvein Trainer v0.5.0 — health_check 分阶段健康检查单测（离线，伪造客户端）。

运行：
    python -m pytest tests/test_health_check.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.health_check as hc


class FakeClient:
    def __init__(self, base=None, ping=None, base_exc=None, ping_exc=None):
        self._base = base or {"level": "ok", "stage": "ready",
                              "detail": "就绪", "pid": 1234, "dll_injected": True}
        self._ping = ping
        self._base_exc = base_exc
        self._ping_exc = ping_exc

    def health_check(self):
        if self._base_exc:
            raise self._base_exc
        return dict(self._base)

    def execute(self, code, timeout=None):
        if self._ping_exc:
            raise self._ping_exc
        return self._ping


class TestHealthCheck(unittest.TestCase):

    def setUp(self):
        self._orig = hc.try_get_client

    def tearDown(self):
        hc.try_get_client = self._orig

    def test_injector_missing(self):
        hc.try_get_client = lambda: (None, "未找到注入器")
        r = hc.health_check()
        self.assertEqual(r["level"], "error")
        self.assertEqual(r["stage"], "injector_missing")
        self.assertIsNone(r["hook_alive"])

    def test_process_missing_passthrough(self):
        base = {"level": "error", "stage": "process", "detail": "未找到进程",
                "pid": None, "dll_injected": False}
        hc.try_get_client = lambda: (FakeClient(base=base), None)
        r = hc.health_check()
        self.assertEqual(r["level"], "error")
        self.assertEqual(r["stage"], "process")

    def test_not_injected_passthrough(self):
        base = {"level": "warn", "stage": "inject", "detail": "DLL 未注入",
                "pid": 1234, "dll_injected": False}
        hc.try_get_client = lambda: (FakeClient(base=base), None)
        r = hc.health_check()
        self.assertEqual(r["level"], "warn")
        self.assertEqual(r["stage"], "inject")
        self.assertFalse(r["dll_injected"])

    def test_hook_alive(self):
        hc.try_get_client = lambda: (FakeClient(ping=(True, 1)), None)
        r = hc.health_check()
        self.assertEqual(r["level"], "ok")
        self.assertEqual(r["stage"], "ready")
        self.assertTrue(r["hook_alive"])

    def test_hook_down(self):
        hc.try_get_client = lambda: (FakeClient(ping=(False, -1)), None)
        r = hc.health_check()
        self.assertEqual(r["level"], "warn")
        self.assertEqual(r["stage"], "hook")
        self.assertFalse(r["hook_alive"])

    def test_ping_exception_state_uncertain(self):
        hc.try_get_client = lambda: (FakeClient(ping_exc=OSError("管道断开")), None)
        r = hc.health_check()
        self.assertEqual(r["level"], "warn")
        self.assertEqual(r["stage"], "hook")
        self.assertIsNone(r["hook_alive"])

    def test_base_check_exception(self):
        hc.try_get_client = lambda: (FakeClient(base_exc=RuntimeError("x")), None)
        r = hc.health_check()
        self.assertEqual(r["level"], "error")
        self.assertEqual(r["stage"], "process")


if __name__ == "__main__":
    unittest.main()
