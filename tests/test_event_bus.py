"""事件总线离线单测。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.event_bus import EventBus, WILDCARD


class TestEventBus(unittest.TestCase):

    def setUp(self):
        self.bus = EventBus()

    def test_subscribe_emit(self):
        received = []
        self.bus.on("game.injected", lambda p: received.append(p))
        self.bus.emit("game.injected", {"pid": 123})
        self.assertEqual(received, [{"pid": 123}])

    def test_once_auto_unsubscribe(self):
        count = []
        self.bus.once("tick", lambda p: count.append(1))
        self.bus.emit("tick")
        self.bus.emit("tick")
        self.assertEqual(len(count), 1)

    def test_wildcard_receives_all(self):
        received = []
        self.bus.on(WILDCARD, lambda p: received.append(p))
        self.bus.emit("a", 1)
        self.bus.emit("b", 2)
        self.assertEqual(received, [1, 2])

    def test_handler_exception_isolated(self):
        ok = []

        def bad(_):
            raise RuntimeError("boom")

        self.bus.on("x", bad)
        self.bus.on("x", lambda _: ok.append(1))
        self.bus.emit("x")  # 不应抛穿
        self.assertEqual(ok, [1])

    def test_off(self):
        received = []
        h = lambda p: received.append(p)
        self.bus.on("y", h)
        self.bus.off("y", h)
        self.bus.emit("y")
        self.assertEqual(received, [])

    def test_subscriber_count(self):
        self.bus.on("a", lambda p: None)
        self.bus.on("b", lambda p: None)
        self.assertEqual(self.bus.subscriber_count(), 2)
        self.assertEqual(self.bus.subscriber_count("a"), 1)


if __name__ == "__main__":
    unittest.main()
