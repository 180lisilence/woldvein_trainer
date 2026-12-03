"""
woldvein Trainer v0.5.0 — Python 插件加载器（错误隔离）

职责：
    从插件目录加载 ``*.py`` 插件，每个插件在独立模块命名空间内执行，
    单个插件抛异常、缺元数据、注册失败都**不影响**其他插件与主程序。

插件约定（放在插件目录下的 .py 文件）：
    PLUGIN_NAME = "示例插件"
    PLUGIN_VERSION = "1.0.0"
    PLUGIN_AUTHOR = "you"            # 可选
    PLUGIN_DESCRIPTION = "做什么"    # 可选
    COMMANDS = {"demo": lambda api, args: "hi"}   # 可选

    def register(api):
        # 接入总线 / 上下文 / 命令；api 见 PluginApi
        ...

    def unregister(api):             # 可选
        ...

隔离策略：
    - 每个插件用 importlib 单独加载，互不共享模块全局表；
    - register/unregister/命令调用全部 try/except，错误落到 PluginRecord.error；
    - 禁用插件不再参与事件/命令分发。

使用方式：
    from src.plugin_loader import PluginManager
    pm = PluginManager("plugins")
    pm.load_all()
    for p in pm.list_plugins():
        print(p["name"], p["enabled"], p["error"])
"""
import importlib.util
import os
import threading

from .logger import log, log_success, log_error, log_warning


class PluginApi:
    """传给插件的受控门面（不暴露主程序内部对象的修改权）。"""

    def __init__(self, manager, context=None, record=None):
        self._manager = manager
        self._context = context
        self._record = record

    @property
    def bus(self):
        return self._manager.bus

    @property
    def context(self):
        return self._context

    def register_command(self, name, handler):
        """向插件管理器登记一条命令（后续由控制台桥分发）。"""
        self._manager.register_plugin_command(self._record, name, handler)

    # 日志透传，避免插件直接摸 logger 全局状态
    def log(self, msg, level="INFO"):
        log(f"[插件] {msg}", level)

    def log_success(self, msg):
        log_success(f"[插件] {msg}")

    def log_warning(self, msg):
        log_warning(f"[插件] {msg}")

    def log_error(self, msg):
        log_error(f"[插件] {msg}")


class PluginRecord:
    """单个插件的装载记录。"""

    def __init__(self, path):
        self.path = path
        self.module = None
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.version = "0.0.0"
        self.author = ""
        self.description = ""
        self.enabled = True
        self.loaded = False
        self.error = None
        self.commands = {}

    def to_dict(self):
        return {
            "name": self.name,
            "version": self.version,
            "author": self.author,
            "description": self.description,
            "enabled": self.enabled,
            "loaded": self.loaded,
            "error": self.error,
            "path": self.path,
            "commands": sorted(self.commands.keys()),
        }


class PluginManager:
    """插件发现、装载、启停、重载与命令分发。"""

    def __init__(self, plugins_dir, bus=None, context=None):
        self._lock = threading.Lock()
        self._dir = os.path.abspath(plugins_dir) if plugins_dir else None
        self._records = {}          # path -> PluginRecord
        self._commands = {}         # command -> (record, handler)
        self._bus = bus
        self._context = context

    @property
    def bus(self):
        if self._bus is None:
            from .event_bus import get_bus
            self._bus = get_bus()
        return self._bus

    # ---------- 发现 ----------
    def discover(self):
        """返回候选插件路径列表（不含 __init__ 与下划线开头文件）。"""
        if not self._dir or not os.path.isdir(self._dir):
            return []
        found = []
        for name in sorted(os.listdir(self._dir)):
            if not name.endswith(".py"):
                continue
            if name == "__init__.py" or name.startswith("_"):
                continue
            found.append(os.path.join(self._dir, name))
        return found

    # ---------- 装载 ----------
    def load_all(self):
        """装载目录下全部插件，返回成功装载数量。"""
        count = 0
        for path in self.discover():
            if self.load_plugin(path):
                count += 1
        return count

    def load_plugin(self, path):
        """装载单个插件。返回是否装载成功（注册失败也算记录在案，不抛穿）。"""
        path = os.path.abspath(path)
        record = self._records.get(path) or PluginRecord(path)

        try:
            spec = importlib.util.spec_from_file_location(
                f"wv_plugin_{os.path.splitext(os.path.basename(path))[0]}", path
            )
            if spec is None or spec.loader is None:
                raise ImportError(f"无法编译插件: {path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            record.module = module

            # 元数据（带兜底，缺字段不报错）
            record.name = getattr(module, "PLUGIN_NAME", record.name)
            record.version = str(getattr(module, "PLUGIN_VERSION", record.version))
            record.author = str(getattr(module, "PLUGIN_AUTHOR", ""))
            record.description = str(getattr(module, "PLUGIN_DESCRIPTION", ""))
            record.commands = dict(getattr(module, "COMMANDS", {}) or {})
            record.error = None

            # 注册钩子（隔离异常）
            api = PluginApi(self, self._context, record)
            register = getattr(module, "register", None)
            if callable(register):
                register(api)

            record.loaded = True
            with self._lock:
                self._records[path] = record
                self._sync_commands(record)
            log_success(f"[插件] 已装载: {record.name} v{record.version}")
            return True
        except Exception as e:
            record.loaded = False
            record.error = str(e)
            with self._lock:
                self._records[path] = record
            log_error(f"[插件] 装载失败 {os.path.basename(path)}: {e}")
            return False

    def reload_plugin(self, path):
        """重载单个插件（先调用旧的 unregister，再重新装载）。"""
        path = os.path.abspath(path)
        record = self._records.get(path)
        if record is not None:
            self._unregister(record)
        return self.load_plugin(path)

    def reload_all(self):
        """重载全部已发现插件。"""
        for path in self.discover():
            self.reload_plugin(path)

    # ---------- 启停 ----------
    def set_enabled(self, name, enabled):
        """按插件名启用/禁用。返回是否找到该插件。"""
        record = self._find_by_name(name)
        if record is None:
            return False
        record.enabled = enabled
        if enabled:
            self._sync_commands(record)
        else:
            self._unsync_commands(record)
        return True

    def unload_all(self):
        """调用所有已装载插件的 unregister 并清空记录。"""
        with self._lock:
            for record in list(self._records.values()):
                self._unregister(record)
            self._records.clear()
            self._commands.clear()

    # ---------- 查询 ----------
    def list_plugins(self):
        """返回插件元信息字典列表（线程安全快照）。"""
        with self._lock:
            return [r.to_dict() for r in self._records.values()]

    def get_plugin(self, name):
        record = self._find_by_name(name)
        return record.to_dict() if record else None

    # ---------- 命令分发 ----------
    def register_plugin_command(self, record, name, handler):
        """插件通过 api.register_command 登记命令，并归属到对应插件记录。"""
        if not callable(handler):
            return
        if record is not None:
            record.commands[name] = handler
        with self._lock:
            self._commands[name] = (record, handler)

    def dispatch_command(self, name, args=None):
        """分发一条插件命令。返回 (success, result_or_error)。"""
        with self._lock:
            entry = self._commands.get(name)
        if entry is None:
            return False, f"未知插件命令: {name}"
        _record, handler = entry
        try:
            return True, handler(self._context, args)
        except Exception as e:
            log_error(f"[插件命令] {name} 异常: {e}")
            return False, str(e)

    def available_commands(self):
        """返回当前可用命令名列表。"""
        with self._lock:
            return sorted(self._commands.keys())

    # ---------- 内部 ----------
    def _find_by_name(self, name):
        for record in self._records.values():
            if record.name == name:
                return record
        return None

    def _sync_commands(self, record):
        for cmd, handler in record.commands.items():
            if callable(handler):
                self._commands[cmd] = (record, handler)

    def _unsync_commands(self, record):
        for cmd in list(self._commands.keys()):
            entry = self._commands[cmd]
            if entry[0] is record:
                del self._commands[cmd]

    def _unregister(self, record):
        if record.module is None or not record.enabled:
            return
        unregister = getattr(record.module, "unregister", None)
        if callable(unregister):
            try:
                unregister(PluginApi(self, self._context))
            except Exception as e:
                log_warning(f"[插件] {record.name} 卸载异常: {e}")
        self._unsync_commands(record)


__all__ = ["PluginManager", "PluginApi", "PluginRecord"]
