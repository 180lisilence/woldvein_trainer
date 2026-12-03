"""
woldvein Trainer v0.5.0 — 事件总线（解耦层）

职责：
    把 UI、监控、热键、插件、Lua 执行层之间的直接互相调用，换成
    “发事件 / 订阅事件”的单向耦合。任何一个订阅者抛异常都不会影响
    其他订阅者，也不会中断发布方。

事件约定：
    topic 为点分字符串，如 ``game.status.changed``；
    订阅 ``*`` 可收到全部事件（用于全局日志/录制）。
    payload 为任意 JSON 可序列化对象。

线程安全：
    订阅表由一把 ``threading.Lock`` 保护；发布时在锁内复制订阅者快照，
    回调在锁外执行，避免回调反订阅造成死锁。

使用方式：
    from src.event_bus import get_bus
    bus = get_bus()
    bus.on("game.injected", lambda payload: print(payload["pid"]))
    bus.emit("game.injected", {"pid": 1234})
"""
import threading

from .logger import log, log_error, log_warning

WILDCARD = "*"


class EventBus:
    """线程安全的发布订阅事件总线。"""

    def __init__(self):
        self._lock = threading.Lock()
        # topic -> {handler: once_flag}
        self._subscribers = {}
        self._wildcard = {}

    # ---------- 订阅 ----------
    def on(self, topic, handler):
        """订阅事件，返回取消订阅函数。"""
        if not callable(handler):
            raise TypeError("handler 必须可调用")
        with self._lock:
            table = self._wildcard if topic == WILDCARD else self._subscribers.setdefault(topic, {})
            table[handler] = False
        return lambda: self.off(topic, handler)

    def once(self, topic, handler):
        """订阅一次，触发后自动取消。"""
        if not callable(handler):
            raise TypeError("handler 必须可调用")
        with self._lock:
            table = self._wildcard if topic == WILDCARD else self._subscribers.setdefault(topic, {})
            table[handler] = True
        return lambda: self.off(topic, handler)

    def off(self, topic, handler):
        """取消订阅。"""
        with self._lock:
            table = self._wildcard if topic == WILDCARD else self._subscribers.get(topic)
            if table and handler in table:
                del table[handler]

    def clear(self, topic=None):
        """清空订阅；不传 topic 清空全部。"""
        with self._lock:
            if topic is None:
                self._subscribers.clear()
                self._wildcard.clear()
            elif topic == WILDCARD:
                self._wildcard.clear()
            else:
                self._subscribers.pop(topic, None)

    # ---------- 发布 ----------
    def emit(self, topic, payload=None):
        """发布事件。所有订阅者隔离执行，异常只记录不外抛。"""
        snapshot = self._collect(topic)
        for handler, once in snapshot:
            try:
                handler(payload)
            except Exception as e:  # 订阅者异常隔离
                log_error(f"[事件总线] 订阅者处理 {topic} 异常: {e}")
            finally:
                if once:
                    self.off(topic, handler)

    def _collect(self, topic):
        """在锁内复制需要执行的 (handler, once) 快照。"""
        with self._lock:
            pairs = []
            for handler, once in list(self._subscribers.get(topic, {}).items()):
                pairs.append((handler, once))
            for handler, once in list(self._wildcard.items()):
                pairs.append((handler, once))
            return pairs

    def subscriber_count(self, topic=None):
        """统计订阅者数量（便于诊断/测试）。"""
        with self._lock:
            if topic is None:
                return sum(len(v) for v in self._subscribers.values()) + len(self._wildcard)
            table = self._wildcard if topic == WILDCARD else self._subscribers.get(topic, {})
            return len(table)


# ---------- 全局单例 ----------
_global_bus = None
_bus_lock = threading.Lock()


def get_bus():
    """惰性全局事件总线单例。"""
    global _global_bus
    if _global_bus is None:
        with _bus_lock:
            if _global_bus is None:
                _global_bus = EventBus()
    return _global_bus


def reset_bus():
    """测试用：清空全局总线。"""
    global _global_bus
    with _bus_lock:
        _global_bus = EventBus()


__all__ = ["EventBus", "get_bus", "reset_bus", "WILDCARD"]
