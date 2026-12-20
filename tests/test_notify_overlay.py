# -*- coding: utf-8 -*-
"""
woldvein Trainer — 外置横幅通知窗数据派生离线单测。

只覆盖 :func:`src.notify_overlay.collect_active` 纯函数，不实例化 Tkinter。

运行：
    python -m pytest tests/test_notify_overlay.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.notify_bus import NotifyBus
from src.notify_overlay import collect_active, LEVEL_STYLE


class TestCollectActive(unittest.TestCase):

    def setUp(self):
        self.bus = NotifyBus(ttl=30, max_items=5)

    def test_disabled_returns_empty(self):
        self.bus.set_enabled(False)
        self.bus.push("不该显示", "success")
        self.assertEqual(collect_active(self.bus), [])

    def test_order_and_level_passthrough(self):
        self.bus.push("第一条", "success")
        self.bus.push("第二条", "error")
        items = collect_active(self.bus)
        self.assertEqual([i["text"] for i in items], ["第一条", "第二条"])
        self.assertEqual(items[0]["level"], "success")
        self.assertEqual(items[1]["level"], "error")

    def test_unknown_level_normalized_to_warning(self):
        self.bus.push("怪级别", "weird")
        items = collect_active(self.bus)
        self.assertEqual(items[0]["level"], "warning")

    def test_text_stringified(self):
        self.bus.push(12345, "success")
        items = collect_active(self.bus)
        self.assertEqual(items[0]["text"], "12345")

    def test_level_style_complete(self):
        for level in ("success", "error", "warning"):
            self.assertIn(level, LEVEL_STYLE)
            self.assertIn("bar", LEVEL_STYLE[level])
            self.assertIn("text", LEVEL_STYLE[level])


if __name__ == "__main__":
    unittest.main()
