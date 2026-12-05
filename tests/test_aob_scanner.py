"""AOB 特征码扫描器离线单测（替身读内存，不打开真实进程）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import injector
from src.aob_scanner import AOBScaner, parse_pattern


def _make_scanner(pid=1234):
    """绕过 OpenProcess 构造扫描器，仅用于离线调用纯扫描逻辑。"""
    scanner = AOBScaner.__new__(AOBScaner)
    scanner.pid = pid
    scanner._h_process = None
    return scanner


class TestParsePattern(unittest.TestCase):
    def test_wildcard(self):
        pattern, mask = parse_pattern("48 8B ?? 48")
        self.assertEqual(pattern, [0x48, 0x8B, 0, 0x48])
        self.assertEqual(mask, [True, True, False, True])

    def test_invalid_byte(self):
        with self.assertRaises(ValueError):
            parse_pattern("48 ZZ 48")


class TestScanRegions(unittest.TestCase):
    def test_finds_match_in_region(self):
        scanner = _make_scanner()
        mem = b"\x90\x90\x48\x8B\xC4\x90"
        scanner._read_memory = lambda addr, size: mem
        addrs = scanner._scan_regions([(0x1000, len(mem), 0)], "48 8B ??", 10)
        self.assertEqual(addrs, [0x1000 + 2])

    def test_no_match(self):
        scanner = _make_scanner()
        scanner._read_memory = lambda addr, size: b"\x00" * 8
        addrs = scanner._scan_regions([(0x1000, 8, 0)], "AA BB CC", 10)
        self.assertEqual(addrs, [])


class TestScanModule(unittest.TestCase):
    def test_scopes_to_module_range(self):
        scanner = _make_scanner()
        module_mem = b"\x00" * 0x10 + b"\xAA\xBB\xCC" + b"\x00" * 0xEF

        def fake_read(addr, size):
            return module_mem[:size] if addr == 0x5000 else None

        scanner._read_memory = fake_read
        original = injector.get_process_modules_ex
        injector.get_process_modules_ex = lambda pid: [
            {"name": "GameAssembly.dll", "base": 0x5000, "size": 0x100}
        ]
        try:
            addrs = scanner.scan_module("GameAssembly.dll", "AA BB CC", 10)
        finally:
            injector.get_process_modules_ex = original
        self.assertEqual(addrs, [0x5010])

    def test_falls_back_to_full_scan_when_no_base(self):
        scanner = _make_scanner()
        injector.get_process_modules_ex = lambda pid: []
        fallback_called = {}

        def fake_scan(pat, max_results=50):
            fallback_called["scan"] = True
            return [0x9999]

        scanner.scan = fake_scan
        addrs = scanner.scan_module("Missing.dll", "AA BB")
        self.assertTrue(fallback_called.get("scan"))
        self.assertEqual(addrs, [0x9999])


if __name__ == "__main__":
    unittest.main()
