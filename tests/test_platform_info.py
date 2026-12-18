"""平台探测与能力位离线单测。"""
import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.platform_info as pi


def _reload_platform(platform: str):
    """按给定 sys.platform 重载 platform_info，返回重载后的模块。"""
    sys.platform = platform
    return importlib.reload(pi)


class TestPlatformInfo(unittest.TestCase):

    def tearDown(self):
        # 还原真实平台，避免污染后续用例
        import platform as _platform
        _reload_platform(_platform.system().lower())

    def test_windows_real_env_supported(self):
        m = _reload_platform("win32")
        self.assertTrue(m.IS_WINDOWS)
        self.assertTrue(m.INJECT_SUPPORTED)
        self.assertTrue(m.is_supported("inject"))
        self.assertEqual(m.unsupported_reason("inject"), "")
        self.assertTrue(m.capabilities()["game_has_native_build"])

    def test_macos_capabilities_disabled_with_reason(self):
        m = _reload_platform("darwin")
        self.assertTrue(m.IS_MACOS)
        self.assertFalse(m.IS_WINDOWS)
        self.assertFalse(m.INJECT_SUPPORTED)
        self.assertFalse(m.is_supported("inject"))
        self.assertFalse(m.is_supported("hotkey"))
        reason = m.unsupported_reason("inject")
        self.assertTrue(reason)
        # 支持的能力原因返回空串
        self.assertEqual(m.unsupported_reason("unknown_feature"), "")

    def test_linux_hotkey_disabled(self):
        m = _reload_platform("linux")
        self.assertTrue(m.IS_LINUX)
        self.assertFalse(m.HOTKEY_SUPPORTED)
        self.assertFalse(m.is_supported("hotkey"))
        self.assertTrue(m.unsupported_reason("hotkey"))

    def test_unknown_feature_treated_as_supported(self):
        m = _reload_platform("darwin")
        self.assertTrue(m.is_supported("definitely_unknown_feature"))

    def test_capabilities_structure(self):
        m = _reload_platform("darwin")
        caps = m.capabilities()
        self.assertEqual(caps["platform"], "macOS")
        self.assertIn("features", caps)
        self.assertIn("inject", caps["features"])
        self.assertFalse(caps["features"]["inject"])


if __name__ == "__main__":
    unittest.main()
