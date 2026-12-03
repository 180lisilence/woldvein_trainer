"""控制台命令桥离线单测。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.console_bridge import ConsoleBridge


class TestConsoleBridge(unittest.TestCase):

    def setUp(self):
        self.calls = []

        def fake_executor(code, timeout=None):
            self.calls.append(code)
            return True, "LUA:" + code

        self.bridge = ConsoleBridge(executor=fake_executor)

    def test_register_and_dispatch(self):
        self.bridge.register("echo", lambda b, a: "ECHO:" + a, "回显")
        ok, out = self.bridge.execute_line("echo hello")
        self.assertTrue(ok)
        self.assertEqual(out, "ECHO:hello")

    def test_lua_command(self):
        ok, out = self.bridge.execute_line("lua return 1")
        self.assertTrue(ok)
        self.assertEqual(out, "LUA:return 1")
        self.assertEqual(self.calls, ["return 1"])

    def test_help_lists_commands(self):
        self.bridge.register("echo", lambda b, a: a, "回显")
        ok, out = self.bridge.execute_line("help")
        self.assertTrue(ok)
        self.assertIn("echo", out)
        self.assertIn("lua", out)

    def test_history(self):
        self.bridge.execute_line("echo a")
        self.bridge.execute_line("echo b")
        self.assertEqual(self.bridge.get_history(), ["echo a", "echo b"])

    def test_unknown_command(self):
        ok, out = self.bridge.execute_line("ghostcmd x")
        self.assertFalse(ok)
        self.assertIn("未知命令", out)

    def test_handler_exception_isolated(self):
        def bad(b, a):
            raise RuntimeError("boom")

        self.bridge.register("bad", bad)
        ok, out = self.bridge.execute_line("bad x")
        self.assertFalse(ok)
        self.assertIn("异常", out)


if __name__ == "__main__":
    unittest.main()
