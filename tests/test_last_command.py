"""最后命令记录器离线单测。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.last_command import LastCommandRecorder


class TestLastCommand(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "last.json")
        self.recorder = LastCommandRecorder(persist_path=self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_and_get(self):
        self.recorder.record("return g_camp ~= nil", True, "true")
        last = self.recorder.get_last()
        self.assertEqual(last["code"], "return g_camp ~= nil")
        self.assertTrue(last["success"])
        self.assertEqual(last["result"], "true")

    def test_persist_reload(self):
        self.recorder.record("local x = 1", False, "boom")
        reloaded = LastCommandRecorder(persist_path=self.path)
        last = reloaded.get_last()
        self.assertEqual(last["code"], "local x = 1")
        self.assertFalse(last["success"])

    def test_clear(self):
        self.recorder.record("x", True, 1)
        self.recorder.clear()
        self.assertIsNone(self.recorder.get_last())
        reloaded = LastCommandRecorder(persist_path=self.path)
        self.assertIsNone(reloaded.get_last())


if __name__ == "__main__":
    unittest.main()
