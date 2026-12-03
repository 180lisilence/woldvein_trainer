"""
woldvein Trainer v0.5.0 — 通用内存扫描后端（可离线测试）

职责：
    把“扫内存”这件事抽象到一个内存后端接口上：
        - 真实环境：后端委托注入器 / ReadProcessMemory（接真机时落地）；
        - 离线测试：用内存段后端（纯 Python bytes）喂数据，直接跑单测。

支持的扫描方式：
    - 精确数值：int32 / int64 / float32 / float64（小端）
    - 原始字符串：utf-8 / utf-16le
    - AOB 特征码：复用 aob_scanner.parse_pattern，支持 ``??`` 通配
    - 二次过滤：在上一轮结果里按新值保留命中地址
    - 指针链：按 ``基址 + 偏移...`` 逐级解引用（64 位）

边界：
    本模块不打开进程、不读真机内存；后端读不到数据时返回 None，扫描
    自动跳过该区域，不抛穿。
"""
import struct
from abc import ABC, abstractmethod

from .aob_scanner import parse_pattern
from .logger import log, log_warning

# 支持的数值编码
VALUE_TYPES = ("int32", "int64", "float32", "float64", "utf8", "utf16le")


class MemoryBackend(ABC):
    """内存后端抽象接口。真实/测试后端分别实现。"""

    @abstractmethod
    def regions(self):
        """返回 [(base_address:int, size:int), ...]。"""

    @abstractmethod
    def read(self, address, size):
        """读取 address 起 size 字节；失败返回 None。"""


class SegmentBackend(MemoryBackend):
    """纯内存段后端（离线测试/回放用）。

    segments: [(base:int, bytes-like), ...]
    """

    def __init__(self, segments):
        self._segments = []
        for base, data in segments:
            self._segments.append((int(base), bytes(data)))

    def regions(self):
        return [(base, len(data)) for base, data in self._segments]

    def read(self, address, size):
        for base, data in self._segments:
            if base <= address < base + len(data):
                end = min(address + size, base + len(data))
                return data[address - base: end - base]
        return None

    def write_segment(self, base, data):
        """测试辅助：追加/替换一段内存。"""
        self._segments = [(b, d) for b, d in self._segments if b != base]
        self._segments.append((int(base), bytes(data)))


def encode_value(value, value_type="int32"):
    """把 Python 值编码为小端字节串。

    value_type: 见 VALUE_TYPES。无法编码时抛 ValueError。
    """
    if value_type == "int32":
        return struct.pack("<i", int(value))
    if value_type == "int64":
        return struct.pack("<q", int(value))
    if value_type == "float32":
        return struct.pack("<f", float(value))
    if value_type == "float64":
        return struct.pack("<d", float(value))
    if value_type == "utf8":
        return str(value).encode("utf-8")
    if value_type == "utf16le":
        return str(value).encode("utf-16le")
    raise ValueError(f"未知值类型: {value_type}")


class ValueScanner:
    """基于内存后端的通用扫描器。"""

    def __init__(self, backend: MemoryBackend):
        self._backend = backend

    # ---------- 基础搜索 ----------
    def _find_bytes(self, needle, max_results=1000):
        """在所有内存段里搜索字节串（允许重叠），返回地址列表。"""
        results = []
        if not needle:
            return results
        for base, size in self._backend.regions():
            if len(results) >= max_results:
                break
            data = self._backend.read(base, size)
            if data is None:
                continue
            start = 0
            while len(results) < max_results:
                idx = data.find(needle, start)
                if idx < 0:
                    break
                results.append(base + idx)
                start = idx + 1
        return results

    def scan_value(self, value, value_type="int32", max_results=1000):
        """按精确值扫描。返回地址列表。"""
        needle = encode_value(value, value_type)
        return self._find_bytes(needle, max_results)

    def scan_pattern(self, pattern_str, max_results=1000):
        """按 AOB 特征码扫描（支持 ?? 通配）。"""
        pattern_bytes, mask = parse_pattern(pattern_str)
        plen = len(pattern_bytes)
        if plen == 0:
            return []
        results = []
        for base, size in self._backend.regions():
            if len(results) >= max_results:
                break
            data = self._backend.read(base, size)
            if data is None:
                continue
            limit = len(data) - plen
            for i in range(limit + 1):
                match = True
                for j in range(plen):
                    if mask[j] and data[i + j] != pattern_bytes[j]:
                        match = False
                        break
                if match:
                    results.append(base + i)
                    if len(results) >= max_results:
                        break
        return results

    # ---------- 二次过滤 ----------
    def filter_results(self, addresses, value, value_type="int32"):
        """在上一轮地址集合里，保留当前编码值匹配新值的地址。"""
        needle = encode_value(value, value_type)
        kept = []
        for addr in addresses:
            data = self._backend.read(addr, len(needle))
            if data == needle:
                kept.append(addr)
        return kept

    # ---------- 指针链 ----------
    def resolve_pointer_chain(self, base, offsets, pointer_size=8):
        """逐级解引用指针链。

        base: 基址（整数地址）；offsets: 各级偏移列表。
        流程：读 base 处指针 -> 加第 1 个偏移 -> 再解引用 ... -> 最终加末偏移。
        任一步读不到有效指针返回 None。
        """
        addr = base
        for i, off in enumerate(offsets):
            raw = self._backend.read(addr, pointer_size)
            if raw is None or len(raw) != pointer_size:
                return None
            ptr = int.from_bytes(raw, "little")
            if ptr == 0:
                return None
            addr = ptr + off
        return addr


__all__ = [
    "MemoryBackend", "SegmentBackend", "ValueScanner",
    "encode_value", "VALUE_TYPES",
]
