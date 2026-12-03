"""
woldvein Trainer v0.5.0 — 中心协调器（GameContext 单例）

职责：
    作为修改器侧的“总状态盘”，统一持有：
        - 事件总线（见 event_bus）
        - 注入器客户端（惰性连接，见 injector_client）
        - 连接/注入/进程 PID 等运行状态快照

业务模块不再各自 ``try_get_client``、各自缓存状态，而是从这里取，
避免多处状态不一致。状态变更统一通过事件总线广播，供 UI/监控/插件订阅。

边界：
    本模块不做注入、不做 Hook、不读游戏内存；那些仍归注入器与 Lua 层。
    注入器不可用时，状态盘照常可用（离线模式），只是通道调用返回错误。
"""
import threading

from .event_bus import get_bus
from .logger import log, log_error, log_warning

DEFAULT_STATE = {
    "pid": None,
    "injected": False,
    "connected": False,
    "injector_version": None,
    "last_status": None,
}


class GameContext:
    """修改器全局上下文协调器（线程安全）。"""

    def __init__(self, bus=None):
        self._lock = threading.Lock()
        self._bus = bus if bus is not None else get_bus()
        self._state = dict(DEFAULT_STATE)
        self._client = None
        self._client_error = None

    # ---------- 总线 ----------
    @property
    def bus(self):
        return self._bus

    # ---------- 客户端（惰性，失败可重试） ----------
    def client(self):
        """返回注入器客户端；拿不到返回 (None, 错误原因)。

        与 ``injector_client.try_get_client`` 语义一致，这里加一层缓存，
        连接成功后复用同一实例；失败原因缓存到下次 ``reset``。
        """
        if self._client is not None:
            return self._client, None
        try:
            from .injector_client import try_get_client
            client, err = try_get_client()
            if client is not None:
                self._client = client
                self._client_error = None
                self.update_state(connected=True, injector_version=getattr(client, "injector_version", None))
            else:
                self._client_error = err
            return client, err
        except Exception as e:  # 兜底，绝不让上下文抛穿
            self._client_error = str(e)
            return None, str(e)

    # ---------- 状态 ----------
    def get_state(self):
        """返回当前状态快照（浅拷贝）。"""
        with self._lock:
            return dict(self._state)

    def update_state(self, **kwargs):
        """合并更新状态并广播 ``context.state.changed``。

        仅接受 DEFAULT_STATE 中已有的键，防止随意塞入脏字段。
        """
        accepted = {}
        for key, value in kwargs.items():
            if key in DEFAULT_STATE:
                accepted[key] = value
            else:
                log_warning(f"[上下文] 忽略未知状态字段: {key}")

        with self._lock:
            self._state.update(accepted)
            snapshot = dict(self._state)

        self._bus.emit("context.state.changed", snapshot)
        return snapshot

    def refresh_status(self):
        """向注入器拉取一次状态并写入快照。

        返回 (status_dict, error_msg)。离线/注入器缺失时 error_msg 非空。
        """
        client, err = self.client()
        if client is None:
            return None, err
        try:
            status = client.status()
            self.update_state(last_status=status, pid=status.get("pid") or self._state.get("pid"))
            return status, None
        except Exception as e:
            log_error(f"[上下文] 拉取状态失败: {e}")
            return None, str(e)

    # ---------- 通道（薄封装，委托客户端） ----------
    def execute(self, code, timeout=None):
        """通过通道投递一段 Lua；不可用时返回 (False, -1)。"""
        client, err = self.client()
        if client is None:
            return False, -1
        try:
            return client.execute(code, timeout)
        except Exception as e:
            log_error(f"[上下文] Lua 投递异常: {e}")
            return False, -1

    def reset(self):
        """清空缓存的客户端与状态（重连/重启场景）。"""
        with self._lock:
            self._client = None
            self._client_error = None
            self._state = dict(DEFAULT_STATE)
        self._bus.emit("context.state.reset", self.get_state())


# ---------- 全局单例 ----------
_global_ctx = None
_ctx_lock = threading.Lock()


def get_context():
    """惰性全局上下文单例。"""
    global _global_ctx
    if _global_ctx is None:
        with _ctx_lock:
            if _global_ctx is None:
                _global_ctx = GameContext()
    return _global_ctx


def reset_context():
    """测试用：重置全局上下文。"""
    global _global_ctx
    with _ctx_lock:
        _global_ctx = GameContext()


__all__ = ["GameContext", "get_context", "reset_context", "DEFAULT_STATE"]
