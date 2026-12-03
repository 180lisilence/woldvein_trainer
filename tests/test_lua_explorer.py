"""
woldvein Trainer v0.5.0 — LuaExplorer 后端方法单测（离线，伪造执行器）。

运行：
    python -m pytest tests/test_lua_explorer.py -v
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.lua_explorer import LuaExplorer


class FakeExecutor:
    def __init__(self, result=(True, 1)):
        self.calls = []
        self.result = result

    def __call__(self, code):
        self.calls.append(code)
        return self.result


class TestLuaExplorer(unittest.TestCase):

    def make(self, result=(True, 1)):
        self.fake = FakeExecutor(result)
        return LuaExplorer(lua_executor=self.fake)

    def test_quote_string_escapes(self):
        self.assertEqual(
            LuaExplorer._quote_lua_string('a"b\\c'),
            '"a\\"b\\\\c"',
        )

    def test_set_value_number(self):
        ex = self.make()
        ok, _ = ex.set_value("g_camp.m_tbSource[1]", 5000)
        self.assertTrue(ok)
        self.assertIn("g_camp.m_tbSource[1] = 5000", self.fake.calls[0])

    def test_set_value_string(self):
        ex = self.make()
        ex.set_value("g_name", "鸿业\"测试", "string")
        self.assertIn('g_name = "鸿业\\"测试"', self.fake.calls[0])

    def test_set_value_boolean(self):
        ex = self.make()
        ex.set_value("g_flag", True, "boolean")
        self.assertIn("g_flag = true", self.fake.calls[0])

    def test_set_value_bad_number(self):
        ex = self.make()
        ok, msg = ex.set_value("x", "abc", "number")
        self.assertFalse(ok)

    def test_get_watch_values(self):
        # 第一条返回成功字符串，第二条模拟失败
        fake = FakeExecutor()
        def exec_func(code):
            if "g_ok" in code:
                return True, "123"
            return False, "err"
        ex = LuaExplorer(lua_executor=exec_func)
        watches = ex.get_watch_values(["g_ok", "g_missing"])
        self.assertEqual(watches["g_ok"], "123")
        self.assertEqual(watches["g_missing"], "[读取失败]")

    def test_export_json_writes_file(self):
        fake = FakeExecutor()
        # list_globals 解析空结果；dump_environment 不执行 Lua
        ex = LuaExplorer(lua_executor=fake)
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "explore.json")
        data, path = ex.export_json(output_file=out)
        self.assertEqual(path, out)
        self.assertTrue(os.path.isfile(out))
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertIn("globals", saved)
        self.assertIn("dump", saved)


if __name__ == "__main__":
    unittest.main()
