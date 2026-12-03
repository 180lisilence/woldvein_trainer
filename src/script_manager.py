"""
woldvein Trainer v0.5.0 — Lua 脚本生态管理器

职责：
    管理 ``scripts/`` 目录下的 Lua 脚本：扫描、解析头部元数据、执行、
    按文件修改时间识别热更新。脚本执行隔离：单个脚本失败只记录到
    该脚本记录，不影响其他脚本与主程序。

脚本头部元数据（注释行，放在文件最前面）：
    -- @name 加一百万金钱
    -- @description 给资金增加 100 万
    -- @author you
    -- @category resource
    -- @enabled true

约定：
    - 文件名兜底作为脚本名；
    - 元数据解析不到的字段给空兜底，不报错；
    - 脚本本体保持原样交给执行层（pcall 由 Lua 侧/引擎层负责）。

使用方式：
    from src.script_manager import ScriptLibrary
    lib = ScriptLibrary("scripts/lua")
    lib.scan()
    ok, result = lib.execute("加一百万金钱")
"""
import os
import re
import threading

from .logger import log, log_success, log_error, log_warning

_META_RE = re.compile(r"^\s*--\s*@([A-Za-z0-9_]+)\s*(.*)$")


def parse_script_header(text):
    """解析 Lua 脚本头部元数据。

    返回：(meta_dict, body_text)
    识别文件开头连续注释/空行里的 ``-- @key value``；
    遇到第一条非注释代码行即结束头部解析。
    """
    meta = {}
    body_lines = []
    header_done = False
    for line in text.splitlines():
        stripped = line.strip()
        if not header_done:
            if stripped == "":
                continue
            if stripped.startswith("--"):
                m = _META_RE.match(line)
                if m:
                    meta[m.group(1).strip().lower()] = m.group(2).strip()
                continue
            header_done = True
        body_lines.append(line)
    body = "\n".join(body_lines).strip()
    # 布尔字段归一化
    if "enabled" in meta:
        meta["enabled"] = meta["enabled"].lower() in ("true", "1", "yes", "on")
    return meta, body


class ScriptRecord:
    """单条 Lua 脚本记录。"""

    def __init__(self, path):
        self.path = path
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.description = ""
        self.author = ""
        self.category = ""
        self.enabled = True
        self.code = ""
        self.mtime = 0.0
        self.dirty = False
        self.last_success = None
        self.last_result = None
        self.last_error = None

    def to_dict(self):
        return {
            "name": self.name,
            "description": self.description,
            "author": self.author,
            "category": self.category,
            "enabled": self.enabled,
            "dirty": self.dirty,
            "last_success": self.last_success,
            "last_error": self.last_error,
            "path": self.path,
        }


class ScriptLibrary:
    """脚本目录的扫描、装载、执行与热重载管理。"""

    def __init__(self, scripts_dir, executor=None, bus=None):
        self._lock = threading.Lock()
        self._dir = os.path.abspath(scripts_dir) if scripts_dir else None
        self._records = {}
        self._executor = executor
        self._bus = bus

    @property
    def bus(self):
        if self._bus is None:
            from .event_bus import get_bus
            self._bus = get_bus()
        return self._bus

    # ---------- 扫描装载 ----------
    def discover(self):
        if not self._dir or not os.path.isdir(self._dir):
            return []
        return [
            os.path.join(self._dir, name)
            for name in sorted(os.listdir(self._dir))
            if name.endswith(".lua")
        ]

    def scan(self):
        """扫描目录并装载脚本内容，返回脚本数量。"""
        for path in self.discover():
            self._load_one(path)
        # 目录里已被删除的脚本同步剔除
        with self._lock:
            alive = set(self.discover())
            for path in list(self._records.keys()):
                if path not in alive:
                    del self._records[path]
        return len(self._records)

    def _load_one(self, path):
        try:
            mtime = os.path.getmtime(path)
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            meta, body = parse_script_header(text)

            record = self._records.get(path) or ScriptRecord(path)
            record.name = meta.get("name", record.name)
            record.description = meta.get("description", "")
            record.author = meta.get("author", "")
            record.category = meta.get("category", "")
            record.enabled = meta.get("enabled", True)
            record.code = body
            record.mtime = mtime
            record.dirty = False
            with self._lock:
                self._records[path] = record
            return record
        except Exception as e:
            log_error(f"[脚本库] 读取脚本失败 {os.path.basename(path)}: {e}")
            return None

    def refresh(self):
        """按 mtime 检查变更，重载被修改的脚本。返回变更脚本数量。"""
        changed = 0
        for path in self.discover():
            record = self._records.get(path)
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if record is None or mtime != record.mtime:
                if self._load_one(path) is not None:
                    changed += 1
            elif record.dirty:
                self._load_one(path)
                changed += 1
        return changed

    # ---------- 查询 ----------
    def list_scripts(self, category=None, only_enabled=False):
        with self._lock:
            records = list(self._records.values())
        out = []
        for r in records:
            if only_enabled and not r.enabled:
                continue
            if category and r.category != category:
                continue
            out.append(r.to_dict())
        return out

    def _resolve(self, name_or_path):
        with self._lock:
            for record in self._records.values():
                if record.path == name_or_path or record.name == name_or_path:
                    return record
        return None

    def get_script(self, name_or_path):
        record = self._resolve(name_or_path)
        return record.to_dict() if record else None

    # ---------- 执行 ----------
    def _default_executor(self, code, timeout=None):
        from .lua_engine import execute_lua_safe
        return execute_lua_safe(code, timeout)

    def execute(self, name_or_path, timeout=None):
        """执行指定脚本。返回 (success, result)。

        禁用脚本直接返回 (False, "脚本已禁用")；
        执行异常被捕获并记录到脚本记录，不外抛。
        """
        record = self._resolve(name_or_path)
        if record is None:
            return False, f"未找到脚本: {name_or_path}"
        if not record.enabled:
            return False, "脚本已禁用"

        executor = self._executor or self._default_executor
        try:
            success, result = executor(record.code, timeout)
        except Exception as e:
            record.last_success = False
            record.last_error = str(e)
            record.last_result = None
            log_error(f"[脚本库] {record.name} 执行异常: {e}")
            self.bus.emit("script.executed", {"name": record.name, "success": False, "error": str(e)})
            return False, str(e)

        record.last_success = bool(success)
        record.last_result = result
        record.last_error = None if success else str(result)
        self.bus.emit("script.executed", {"name": record.name, "success": bool(success), "result": result})
        if success:
            log_success(f"[脚本库] 执行成功: {record.name}")
        else:
            log_warning(f"[脚本库] 执行失败: {record.name} -> {result}")
        return bool(success), result

    def reload(self, name_or_path):
        """强制重载单条脚本。"""
        record = self._resolve(name_or_path)
        if record is None:
            return False
        self._load_one(record.path)
        return True


__all__ = ["ScriptLibrary", "ScriptRecord", "parse_script_header"]
