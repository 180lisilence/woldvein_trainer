"""进程句柄缓存 / 存活判定降级路径离线单测（不打开真实进程）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import process_handle_cache as cache


class TestProcessAlive(unittest.TestCase):
    def tearDown(self):
        import psutil as real_psutil
        cache.psutil = real_psutil

    def test_no_psutil_returns_false_without_raise(self):
        cache.psutil = None
        self.assertFalse(cache._is_process_alive(1234))

    def test_missing_pid_returns_false(self):
        self.assertFalse(cache._is_process_alive(999999))

    def test_psutil_exception_degrades_to_false(self):
        class Boom:
            @staticmethod
            def pid_exists(_pid):
                raise RuntimeError("simulated psutil failure")

        cache.psutil = Boom
        self.assertFalse(cache._is_process_alive(1234))


if __name__ == "__main__":
    unittest.main()
