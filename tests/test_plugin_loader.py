"""插件加载器离线单测（临时目录装载假插件）。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.plugin_loader import PluginManager

GOOD_PLUGIN = '''
PLUGIN_NAME = "插件A"
PLUGIN_VERSION = "1.0.0"
PLUGIN_AUTHOR = "tester"
PLUGIN_DESCRIPTION = "测试插件"

def register(api):
    api.register_command("hello", cmd)

def cmd(ctx, args):
    return "A:" + str(args)
'''

BROKEN_PLUGIN = '''
raise RuntimeError("初始化崩溃")
'''


class TestPluginLoader(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        with open(os.path.join(self.dir, "good.py"), "w", encoding="utf-8") as f:
            f.write(GOOD_PLUGIN)
        with open(os.path.join(self.dir, "broken.py"), "w", encoding="utf-8") as f:
            f.write(BROKEN_PLUGIN)
        self.pm = PluginManager(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_good_plugin(self):
        count = self.pm.load_all()
        self.assertEqual(count, 1)  # broken 不计成功
        plugins = {p["name"]: p for p in self.pm.list_plugins()}
        self.assertIn("插件A", plugins)
        self.assertTrue(plugins["插件A"]["loaded"])
        self.assertEqual(plugins["插件A"]["version"], "1.0.0")
        self.assertIsNone(plugins["插件A"]["error"])

    def test_broken_plugin_isolated(self):
        self.pm.load_all()
        plugins = {p["name"]: p for p in self.pm.list_plugins()}
        broken = plugins["broken"]
        self.assertFalse(broken["loaded"])
        self.assertIsNotNone(broken["error"])

    def test_dispatch_plugin_command(self):
        self.pm.load_all()
        ok, result = self.pm.dispatch_command("hello", "world")
        self.assertTrue(ok)
        self.assertEqual(result, "A:world")

    def test_disable_unsyncs_command(self):
        self.pm.load_all()
        self.assertTrue(self.pm.set_enabled("插件A", False))
        ok, result = self.pm.dispatch_command("hello")
        self.assertFalse(ok)
        self.assertIn("未知插件命令", result)

    def test_unknown_command(self):
        self.pm.load_all()
        ok, result = self.pm.dispatch_command("nope")
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
