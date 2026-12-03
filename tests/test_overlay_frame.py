"""
woldvein Trainer v0.5.0 — Overlay 消息帧构造单测（离线）。

运行：
    python -m pytest tests/test_overlay_frame.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.overlay_controller import _build_frame


class TestBuildFrame(unittest.TestCase):

    def test_appends_newline(self):
        self.assertEqual(_build_frame("visible=true"), b"visible=true\n")

    def test_keeps_existing_newline(self):
        self.assertEqual(_build_frame("status\n"), b"status\n")

    def test_utf8_encoding(self):
        frame = _build_frame("资源: 金钱=100")
        self.assertIsInstance(frame, bytes)
        self.assertTrue(frame.endswith(b"\n"))
        self.assertIn("资源".encode("utf-8"), frame)

    def test_non_string_coerced(self):
        self.assertEqual(_build_frame(123), b"123\n")


if __name__ == "__main__":
    unittest.main()
