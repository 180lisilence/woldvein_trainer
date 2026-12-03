"""
woldvein Trainer v0.5.0 — 操作历史持久化与回放

职责：
    把可追溯的修改操作落盘到本地 JSON，支持：
        - 记录一条操作（分类、标题、正向 Lua、撤销 Lua、快照、标签）
        - 按分类/标签查询，删除单条
        - 顺序回放：按记录先后逐条投递正向 Lua
        - 单条撤销：执行该记录登记的撤销 Lua

与既有模块的分工：
    - operation_history / nonlinear_history 负责内存里的 undo/redo 栈与分支树；
    - 本模块负责**跨会话持久化**与**离线可回放**，不替代内存栈。

边界：
    回放/撤销都走可注入的 executor（默认委托 lua_engine）；
    执行异常被逐条捕获，不中断后续条目；游戏内真实数据状态以真机为准。
"""
import os
import threading
import time
import uuid

from .atomic_file import atomic_write_json
from .constants import runtime_config_dir
from .logger import log, log_success, log_error, log_warning

DEFAULT_FILENAME = "operation_history.json"


class HistoryStore:
    """操作记录持久化仓库。"""

    def __init__(self, persist_path=None, executor=None):
        self._lock = threading.Lock()
        self._path = persist_path or os.path.join(runtime_config_dir(), DEFAULT_FILENAME)
        self._executor = executor
        self._records = {}
        self._load()

    # ---------- 写入 ----------
    def add(self, category, title, lua="", undo_lua="", snapshot=None, tag=""):
        """新增一条操作记录并落盘。返回记录字典。"""
        record = {
            "id": uuid.uuid4().hex[:12],
            "ts": time.time(),
            "category": category,
            "title": title,
            "lua": lua,
            "undo_lua": undo_lua,
            "snapshot": snapshot or {},
            "tag": tag,
        }
        with self._lock:
            self._records[record["id"]] = record
            self._persist_locked()
        return dict(record)

    def remove(self, record_id):
        """删除单条记录。返回是否删除成功。"""
        with self._lock:
            existed = self._records.pop(record_id, None) is not None
            if existed:
                self._persist_locked()
        return existed

    # ---------- 查询 ----------
    def list_records(self, category=None, tag=None):
        with self._lock:
            records = list(self._records.values())
        if category is not None:
            records = [r for r in records if r["category"] == category]
        if tag is not None:
            records = [r for r in records if r["tag"] == tag]
        records.sort(key=lambda r: r["ts"])
        return [dict(r) for r in records]

    def get(self, record_id):
        with self._lock:
            record = self._records.get(record_id)
            return dict(record) if record else None

    def categories(self):
        with self._lock:
            return sorted({r["category"] for r in self._records.values()})

    # ---------- 回放 / 撤销 ----------
    def _default_executor(self, code, timeout=None):
        from .lua_engine import execute_lua_safe
        return execute_lua_safe(code, timeout)

    def replay(self, record_ids=None, executor=None, stop_on_error=False):
        """按顺序回放操作。

        record_ids: 指定记录 ID 列表；不传则按时间顺序回放全部。
        返回 [{"id", "success", "result"}, ...]。
        """
        executor = executor or self._executor or self._default_executor
        if record_ids is None:
            records = self.list_records()
        else:
            records = [self.get(rid) for rid in record_ids]
            records = [r for r in records if r]

        results = []
        for record in records:
            lua = record.get("lua") or ""
            if not lua:
                results.append({"id": record["id"], "success": False, "result": "空操作脚本"})
                continue
            try:
                success, result = executor(lua)
            except Exception as e:
                success, result = False, str(e)
            results.append({"id": record["id"], "success": bool(success), "result": result})
            if not success:
                log_warning(f"[历史回放] {record['title']} 失败: {result}")
                if stop_on_error:
                    break
        return results

    def undo(self, record_id, executor=None):
        """执行某条记录的撤销 Lua。返回 (success, result)。"""
        record = self.get(record_id)
        if record is None:
            return False, "记录不存在"
        undo_lua = record.get("undo_lua") or ""
        if not undo_lua:
            return False, "该操作未登记撤销脚本"
        executor = executor or self._executor or self._default_executor
        try:
            return executor(undo_lua)
        except Exception as e:
            log_error(f"[历史撤销] {record_id} 异常: {e}")
            return False, str(e)

    # ---------- 持久化 ----------
    def _persist_locked(self):
        try:
            atomic_write_json(self._path, list(self._records.values()))
        except OSError as e:
            log_error(f"[历史持久化] 写入失败: {e}")

    def _load(self):
        if not os.path.exists(self._path):
            return
        try:
            import json
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                for record in data:
                    if isinstance(record, dict) and "id" in record:
                        self._records[record["id"]] = record
        except (OSError, json.JSONDecodeError) as e:
            log_error(f"[历史持久化] 读取失败: {e}")
            self._records = {}


# ---------- 全局单例 ----------
_global_store = None
_store_lock = threading.Lock()


def get_store():
    """惰性全局历史仓库单例。"""
    global _global_store
    if _global_store is None:
        with _store_lock:
            if _global_store is None:
                _global_store = HistoryStore()
    return _global_store


def reset_store():
    """测试用：重置全局仓库。"""
    global _global_store
    with _store_lock:
        _global_store = HistoryStore()


__all__ = ["HistoryStore", "get_store", "reset_store", "DEFAULT_FILENAME"]
