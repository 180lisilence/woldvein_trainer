"""
woldvein Trainer v0.5.0 — 最后执行命令记录器

职责：
    记录最近一次投递到游戏的 Lua 命令及其结果，供“重复执行 / 回显 /
    诊断”复用。记录线程安全；可选原子持久化到本地 JSON，重启后可恢复
    上一条命令（不含游戏内被改动的数据状态）。

持久化文件默认放在程序可写目录（constants.runtime_config_dir），
可通过构造参数覆盖路径。
"""
import os
import threading
import time

from .atomic_file import atomic_write_json
from .constants import runtime_config_dir
from .logger import log, log_error

DEFAULT_FILENAME = "last_command.json"


class LastCommandRecorder:
    """最后命令记录器（单条覆盖式）。"""

    def __init__(self, persist_path=None):
        self._lock = threading.Lock()
        self._path = persist_path or os.path.join(runtime_config_dir(), DEFAULT_FILENAME)
        self._record = None
        self._load()

    def record(self, code, success=False, result=None, persist=True):
        """记录一条执行记录。

        code: Lua 源码；success: 是否成功；result: 返回值（可序列化）。
        """
        record = {
            "ts": time.time(),
            "code": code,
            "success": bool(success),
            "result": result,
        }
        with self._lock:
            self._record = record
            if persist:
                self._persist_locked()
        return dict(record)

    def get_last(self):
        """返回最近记录的拷贝；没有记录返回 None。"""
        with self._lock:
            return dict(self._record) if self._record else None

    def clear(self, persist=True):
        with self._lock:
            self._record = None
            if persist:
                self._persist_locked()

    # ---------- 持久化 ----------
    def _persist_locked(self):
        try:
            atomic_write_json(self._path, self._record)
        except OSError as e:
            log_error(f"[命令记录] 持久化失败: {e}")

    def _load(self):
        if not os.path.exists(self._path):
            return
        try:
            import json
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "code" in data:
                self._record = data
        except (OSError, json.JSONDecodeError) as e:
            log_error(f"[命令记录] 读取历史失败: {e}")
            self._record = None


# ---------- 全局单例 ----------
_global_recorder = None
_recorder_lock = threading.Lock()


def get_recorder():
    """惰性全局记录器单例。"""
    global _global_recorder
    if _global_recorder is None:
        with _recorder_lock:
            if _global_recorder is None:
                _global_recorder = LastCommandRecorder()
    return _global_recorder


def reset_recorder():
    """测试用：重置全局记录器。"""
    global _global_recorder
    with _recorder_lock:
        _global_recorder = LastCommandRecorder()


__all__ = ["LastCommandRecorder", "get_recorder", "reset_recorder", "DEFAULT_FILENAME"]
