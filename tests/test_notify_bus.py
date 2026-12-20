# -*- coding: utf-8 -*-
"""
woldvein Trainer — 游戏内通知总线离线单测。

运行：
    python -m pytest tests/test_notify_bus.py -v
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.notify_bus import NotifyBus, get_notify_bus, DEFAULT_TTL


class TestNotifyBus(unittest.TestCase):

    def setUp(self):
        self.bus = NotifyBus(ttl=DEFAULT_TTL, max_items=5)

    def test_push_active_order(self):
        self.bus.push("第一条", "success")
        self.bus.push("第二条", "error")
        active = self.bus.active()
        self.assertEqual([n["text"] for n in active], ["第一条", "第二条"])
        self.assertEqual(active[0]["level"], "success")
        self.assertEqual(active[1]["level"], "error")

    def test_disabled_drops_notifications(self):
        self.bus.set_enabled(False)
        self.assertIsNone(self.bus.push("不该显示", "warning"))
        self.assertEqual(self.bus.active(), [])
        # 重新开启后恢复
        self.bus.set_enabled(True)
        self.bus.push("恢复后", "success")
        self.assertEqual([n["text"] for n in self.bus.active()], ["恢复后"])

    def test_max_items_drops_oldest(self):
        for i in range(6):
            self.bus.push(f"通知{i}", "success")
        active = self.bus.active()
        self.assertEqual(len(active), 5)
        self.assertEqual(active[0]["text"], "通知1")
        self.assertEqual(active[-1]["text"], "通知5")

    def test_ttl_expiry(self):
        bus = NotifyBus(ttl=0.1)
        bus.push("快过期", "success")
        time.sleep(0.15)
        self.assertEqual(bus.active(), [])

    def test_empty_text_dropped(self):
        self.assertIsNone(self.bus.push("", "success"))
        self.assertIsNone(self.bus.push("   ", "success"))
        self.assertEqual(self.bus.active(), [])

    def test_clear(self):
        self.bus.push("a", "success")
        self.bus.push("b", "success")
        self.bus.clear()
        self.assertEqual(self.bus.active(), [])

    def test_singleton(self):
        self.assertIs(get_notify_bus(), get_notify_bus())


if __name__ == "__main__":
    unittest.main()
