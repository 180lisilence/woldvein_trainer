"""
woldvein Trainer v0.5.0 — 控制台命令后端桥接

职责：
    提供一套与 UI/Overlay 解耦的命令分发后端。后续无论是 tk 控制台、
    ImGui Overlay 输入框还是脚本通道，都接同一个 Bridge：
        - 命令注册表：命令名 -> 处理函数 + 帮助文本
        - 行解析：首词为命令，其余为参数串
        - 历史记录：线程安全保存最近 N 条输入
        - 结果归一：处理函数返回字符串；异常被捕获为错误输出

内置命令：
    help              列出全部命令
    status            查看上下文/连接状态
    lua <代码>        投递一段 Lua 到游戏执行
    history           打印最近输入历史

注意：
    本模块只做命令路由与文本归一，不渲染界面；真实通道不可用时，
    lua 命令返回通道错误提示，不抛穿。
"""
import threading
from collections import deque

from .logger import log, log_error, log_warning


class CommandSpec:
    """一条命令的登记信息。"""

    def __init__(self, name, handler, help_text=""):
        self.name = name
        self.handler = handler
        self.help_text = help_text

    def to_dict(self):
        return {"name": self.name, "help": self.help_text}


class ConsoleBridge:
    """控制台命令分发桥（线程安全）。"""

    def __init__(self, context=None, executor=None, bus=None, history_limit=100):
        self._lock = threading.Lock()
        self._commands = {}
        self._history = deque(maxlen=history_limit)
        self._context = context
        self._executor = executor
        self._bus = bus
        self._register_builtins()

    # ---------- 接入 ----------
    @property
    def context(self):
        if self._context is None:
            from .game_context import get_context
            self._context = get_context()
        return self._context

    @property
    def bus(self):
        if self._bus is None:
            from .event_bus import get_bus
            self._bus = get_bus()
        return self._bus

    def set_executor(self, executor):
        """注入自定义 Lua 执行函数，签名 (code, timeout) -> (success, result)。"""
        self._executor = executor

    # ---------- 注册 ----------
    def register(self, name, handler, help_text=""):
        """登记命令。handler 签名: handler(bridge, args:str) -> str。"""
        if not callable(handler):
            raise TypeError("命令处理函数必须可调用")
        with self._lock:
            self._commands[name] = CommandSpec(name, handler, help_text)

    def unregister(self, name):
        with self._lock:
            self._commands.pop(name, None)

    def list_commands(self):
        with self._lock:
            return [spec.to_dict() for spec in self._commands.values()]

    # ---------- 分发 ----------
    def execute_line(self, line):
        """执行一行输入。返回 (success: bool, output: str)。"""
        line = (line or "").strip()
        if not line:
            return False, ""

        with self._lock:
            self._history.append(line)

        parts = line.split(maxsplit=1)
        name = parts[0].lower()
        args = parts[1].strip() if len(parts) > 1 else ""

        with self._lock:
            spec = self._commands.get(name)
        if spec is None:
            msg = f"未知命令: {name}（输入 help 查看可用命令）"
            self.bus.emit("console.command", {"line": line, "success": False, "error": msg})
            return False, msg

        try:
            output = spec.handler(self, args)
            success = True
        except Exception as e:
            output = f"命令异常: {e}"
            success = False
            log_error(f"[控制台] {name} 异常: {e}")

        self.bus.emit("console.command", {"line": line, "success": success, "output": output})
        return success, str(output)

    def get_history(self, limit=None):
        with self._lock:
            items = list(self._history)
        return items[-limit:] if limit else items

    # ---------- 内置命令 ----------
    def _register_builtins(self):
        self.register("help", self._cmd_help, "列出全部可用命令")
        self.register("status", self._cmd_status, "查看连接/注入状态")
        self.register("lua", self._cmd_lua, "投递一段 Lua，用法: lua <代码>")
        self.register("history", lambda b, a: "\n".join(b.get_history()) or "(空)", "打印输入历史")

    def _cmd_help(self, bridge, args):
        rows = bridge.list_commands()
        if not rows:
            return "(无命令)"
        width = max(len(r["name"]) for r in rows)
        lines = [f"{r['name'].ljust(width)}  {r['help']}" for r in rows]
        return "可用命令:\n" + "\n".join(lines)

    def _cmd_status(self, bridge, args):
        status, err = self.context.refresh_status()
        if err:
            return f"离线/通道不可用: {err}"
        return "\n".join(f"{k}: {v}" for k, v in sorted(status.items()))

    def _cmd_lua(self, bridge, args):
        if not args:
            return "用法: lua <代码>"
        executor = self._executor or self.context.execute
        try:
            success, result = executor(args)
        except Exception as e:
            return f"Lua 执行异常: {e}"
        return str(result) if success else f"[失败] {result}"


__all__ = ["ConsoleBridge", "CommandSpec"]
