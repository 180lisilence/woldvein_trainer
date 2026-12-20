# -*- coding: utf-8 -*-
"""
woldvein Trainer — 游戏内通知通道离线单测。

覆盖纯函数与总线去重投递逻辑，伪造执行器 / 交付器，不连游戏、不起线程。

运行：
    python -m pytest tests/test_notify_game.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import notify_game
from src.notify_game import (
    GameNoticePusher,
    format_notice,
    normalize_level,
    LEVEL_PREFIX,
    BUBBLE_MAX_LEN,
)


class FakeBus:
    """伪造通知总线，返回固定快照。"""

    def __init__(self, items=None):
        self._items = items or []

    def active(self):
        return self._items

    def is_enabled(self):
        return True


class TestNormalizeLevel(unittest.TestCase):

    def test_known_level_passthrough(self):
        self.assertEqual(normalize_level("success"), "success")
        self.assertEqual(normalize_level("error"), "error")
        self.assertEqual(normalize_level("warning"), "warning")

    def test_unknown_falls_back_warning(self):
        self.assertEqual(normalize_level("weird"), "warning")
        self.assertEqual(normalize_level(None), "warning")
        self.assertEqual(normalize_level(""), "warning")


class TestFormatNotice(unittest.TestCase):

    def test_prefix_by_level(self):
        self.assertEqual(format_notice("金钱 +100", "success"), "✓ 金钱 +100")
        self.assertEqual(format_notice("写入失败", "error"), "✗ 写入失败")
        self.assertEqual(format_notice("请先存档", "warning"), "! 请先存档")

    def test_empty_text_returns_empty(self):
        self.assertEqual(format_notice("", "success"), "")
        self.assertEqual(format_notice("   ", "error"), "")

    def test_unknown_level_uses_warning_prefix(self):
        self.assertEqual(format_notice("怪级别", "weird"), "! 怪级别")

    def test_truncation_with_ellipsis(self):
        body = "字" * (BUBBLE_MAX_LEN + 10)
        out = format_notice(body, "success")
        self.assertLessEqual(len(out), BUBBLE_MAX_LEN)
        self.assertTrue(out.endswith("…"))
        self.assertTrue(out.startswith("✓ "))

    def test_non_string_stringified(self):
        self.assertEqual(format_notice(12345, "success"), "✓ 12345")


class TestPushBubble(unittest.TestCase):

    def setUp(self):
        self._original = notify_game.execute_lua_safe
        self.calls = []

        def fake_executor(code, timeout=None):
            self.calls.append(code)
            return True, "[成功] 测试返回"

        notify_game.execute_lua_safe = fake_executor
        self.addCleanup(setattr, notify_game, "execute_lua_safe", self._original)

    def test_template_filled_and_escaped(self):
        ok, _ = notify_game.push_bubble('金钱"翻倍"', "success")
        self.assertTrue(ok)
        self.assertEqual(len(self.calls), 1)
        code = self.calls[0]
        # Lua 源码里引号已被反斜杠转义为 \"
        self.assertIn('✓ 金钱\\"翻倍\\"', code)
        self.assertIn('\\"翻倍\\"', code)

    def test_empty_text_not_executed(self):
        ok, msg = notify_game.push_bubble("   ", "error")
        self.assertFalse(ok)
        self.assertEqual(len(self.calls), 0)


class TestPushBanner(unittest.TestCase):

    def setUp(self):
        self._original = notify_game.execute_lua_safe
        self.calls = []

        def fake_executor(code, timeout=None):
            self.calls.append(code)
            return True, "[成功] 测试返回"

        notify_game.execute_lua_safe = fake_executor
        self.addCleanup(setattr, notify_game, "execute_lua_safe", self._original)

    def test_update_template_includes_level_and_ttl(self):
        ok, _ = notify_game.push_banner("时间 ×8", "success")
        self.assertTrue(ok)
        code = self.calls[0]
        self.assertIn("__trainer_notify.level", code)
        self.assertIn("now + 3.5", code)

    def test_empty_text_not_executed(self):
        ok, _ = notify_game.push_banner("", "warning")
        self.assertFalse(ok)
        self.assertEqual(len(self.calls), 0)


class TestPusherDelivery(unittest.TestCase):

    def setUp(self):
        self.bubble_calls = []
        self.banner_calls = []
        self._orig_bubble = notify_game.push_bubble
        self._orig_banner = notify_game.push_banner
        notify_game.push_bubble = lambda text, level: self.bubble_calls.append((text, level)) or (True, "")
        notify_game.push_banner = lambda text, level: self.banner_calls.append((text, level)) or (True, "")
        self.addCleanup(setattr, notify_game, "push_bubble", self._orig_bubble)
        self.addCleanup(setattr, notify_game, "push_banner", self._orig_banner)

    def test_dedup_by_notice_id(self):
        bus = FakeBus([
            {"id": 1, "text": "第一条", "level": "success"},
            {"id": 2, "text": "第二条", "level": "error"},
        ])
        pusher = GameNoticePusher(bus=bus, channel="bubble")
        pusher._flush_once()
        pusher._flush_once()  # 第二次不应重复投递
        self.assertEqual(len(self.bubble_calls), 2)
        self.assertEqual(len(self.banner_calls), 0)

    def test_bubble_channel_default(self):
        bus = FakeBus([{"id": 1, "text": "提示", "level": "warning"}])
        pusher = GameNoticePusher(bus=bus)
        pusher._flush_once()
        self.assertEqual(self.bubble_calls, [("提示", "warning")])

    def test_banner_channel_routes_to_banner(self):
        bus = FakeBus([{"id": 1, "text": "成功", "level": "success"}])
        pusher = GameNoticePusher(bus=bus, channel="banner")
        pusher._flush_once()
        self.assertEqual(self.banner_calls, [("成功", "success")])

    def test_unknown_channel_falls_back_bubble(self):
        bus = FakeBus([{"id": 1, "text": "x", "level": "success"}])
        pusher = GameNoticePusher(bus=bus, channel="weird")
        pusher._flush_once()
        self.assertEqual(len(self.bubble_calls), 1)
        self.assertEqual(len(self.banner_calls), 0)


if __name__ == "__main__":
    unittest.main()
