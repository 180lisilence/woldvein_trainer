"""Lua 脚本管理器离线单测。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.script_manager import ScriptLibrary, parse_script_header

ENABLED_LUA = '''-- @name 加钱
-- @description 资金增加
-- @category resource
-- @enabled true
local amt = 1000000
return amt
'''

DISABLED_LUA = '''-- @name 旧脚本
-- @enabled false
return 1
'''


class TestScriptManager(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        with open(os.path.join(self.dir, "add_money.lua"), "w", encoding="utf-8") as f:
            f.write(ENABLED_LUA)
        with open(os.path.join(self.dir, "old.lua"), "w", encoding="utf-8") as f:
            f.write(DISABLED_LUA)
        self.executed = []

        def fake_executor(code, timeout=None):
            self.executed.append(code)
            return True, "done"

        self.lib = ScriptLibrary(self.dir, executor=fake_executor)

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_header(self):
        meta, body = parse_script_header(ENABLED_LUA)
        self.assertEqual(meta["name"], "加钱")
        self.assertEqual(meta["category"], "resource")
        self.assertTrue(meta["enabled"])
        self.assertIn("amt", body)

    def test_scan_lists_metadata(self):
        self.lib.scan()
        scripts = {s["name"]: s for s in self.lib.list_scripts()}
        self.assertIn("加钱", scripts)
        self.assertEqual(scripts["加钱"]["description"], "资金增加")
        self.assertTrue(scripts["加钱"]["enabled"])
        self.assertFalse(scripts["旧脚本"]["enabled"])

    def test_execute_enabled_script(self):
        self.lib.scan()
        ok, result = self.lib.execute("加钱")
        self.assertTrue(ok)
        self.assertEqual(result, "done")
        self.assertTrue(self.executed)

    def test_disabled_script_skipped(self):
        self.lib.scan()
        ok, result = self.lib.execute("旧脚本")
        self.assertFalse(ok)
        self.assertIn("禁用", result)
        self.assertEqual(self.executed, [])

    def test_execute_unknown(self):
        self.lib.scan()
        ok, result = self.lib.execute("不存在")
        self.assertFalse(ok)
        self.assertIn("未找到", result)

    def test_category_filter(self):
        self.lib.scan()
        resource = self.lib.list_scripts(category="resource")
        self.assertEqual(len(resource), 1)


if __name__ == "__main__":
    unittest.main()
