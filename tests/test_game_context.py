"""GameContext 中心协调器离线单测（不连注入器）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.event_bus import EventBus
from src.game_context import GameContext


class TestGameContext(unittest.TestCase):

    def setUp(self):
        self.bus = EventBus()
        self.ctx = GameContext(bus=self.bus)

    def test_default_state(self):
        state = self.ctx.get_state()
        self.assertIsNone(state["pid"])
        self.assertFalse(state["injected"])
        self.assertFalse(state["connected"])

    def test_update_state_emits_event(self):
        events = []
        self.bus.on("context.state.changed", lambda p: events.append(p))
        self.ctx.update_state(pid=4321, injected=True)
        state = self.ctx.get_state()
        self.assertEqual(state["pid"], 4321)
        self.assertTrue(state["injected"])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["pid"], 4321)

    def test_unknown_state_field_ignored(self):
        self.ctx.update_state(unknown_field=1)
        self.assertNotIn("unknown_field", self.ctx.get_state())

    def test_offline_execute_returns_failure(self):
        # 通道不可用：execute 必须兜底返回 (False, -1)，不抛穿
        self.ctx.client = lambda: (None, "offline")
        ok, result = self.ctx.execute("return 1")
        self.assertFalse(ok)
        self.assertEqual(result, -1)

    def test_refresh_status_offline(self):
        # 强制通道不可用：refresh_status 必须兜底返回 (None, 错误)，不抛穿
        self.ctx.client = lambda: (None, "offline")
        status, err = self.ctx.refresh_status()
        self.assertIsNone(status)
        self.assertEqual(err, "offline")

    def test_reset_restores_default(self):
        self.ctx.update_state(pid=1, injected=True)
        self.ctx.reset()
        state = self.ctx.get_state()
        self.assertIsNone(state["pid"])
        self.assertFalse(state["injected"])


if __name__ == "__main__":
    unittest.main()
