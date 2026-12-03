"""通用内存扫描后端离线单测（纯内存段替身）。"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.memory_scanner import SegmentBackend, ValueScanner, encode_value


class TestMemoryScanner(unittest.TestCase):

    def setUp(self):
        mem = bytearray(16)
        struct.pack_into("<i", mem, 0, 123456)
        struct.pack_into("<i", mem, 8, 123456)
        segments = [
            (0x1000, mem),
            (0x2000, b"MARKER!"),
            (0x3000, (0x2000).to_bytes(8, "little")),
        ]
        self.backend = SegmentBackend(segments)
        self.scanner = ValueScanner(self.backend)

    def test_scan_int32(self):
        addrs = self.scanner.scan_value(123456, "int32")
        self.assertEqual(sorted(addrs), [0x1000, 0x1008])

    def test_scan_pattern_wildcard(self):
        # 123456 = 0x0001E240，小端 40 E2 01 00
        addrs = self.scanner.scan_pattern("40 E2 ?? 00")
        self.assertEqual(sorted(addrs), [0x1000, 0x1008])

    def test_filter_results_keeps_match(self):
        addrs = self.scanner.scan_value(123456, "int32")
        kept = self.scanner.filter_results(addrs, 123456, "int32")
        self.assertEqual(sorted(kept), [0x1000, 0x1008])

    def test_filter_results_drops_mismatch(self):
        addrs = self.scanner.scan_value(123456, "int32")
        kept = self.scanner.filter_results(addrs, 999, "int32")
        self.assertEqual(kept, [])

    def test_pointer_chain(self):
        final = self.scanner.resolve_pointer_chain(0x3000, [0])
        self.assertEqual(final, 0x2000)

    def test_encode_value_types(self):
        self.assertEqual(encode_value(1, "int32"), struct.pack("<i", 1))
        self.assertEqual(encode_value("ab", "utf16le"), "ab".encode("utf-16le"))


if __name__ == "__main__":
    unittest.main()
