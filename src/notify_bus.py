# -*- coding: utf-8 -*-
"""游戏内通知栏总线（顶部横幅堆叠，几秒自动消失）。

Python 侧职责：
    - 维护活跃通知队列（多条堆叠、数量上限、TTL 过期）
    - 总开关关闭时丢弃通知（动作仍在后台执行，只是不显示）
    - 渲染层（Overlay DLL）取 active() 列表绘制到游戏画面

通知本身不承担操作入口，只展示修改器下发的操作结果 / 成功提示。
"""
import itertools
import threading
import time

DEFAULT_TTL = 3.5
MAX_ITEMS = 5


class Notice:
    """单条游戏内通知。"""

    __slots__ = ("id", "text", "level", "created", "ttl")

    def __init__(self, nid, text, level, created, ttl):
        self.id = nid
        self.text = text
        self.level = level
        self.created = created
        self.ttl = ttl

    def is_expired(self, now=None):
        now = time.monotonic() if now is None else now
        return now - self.created >= self.ttl

    def as_dict(self):
        return {
            "id": self.id,
            "text": self.text,
            "level": self.level,
            "age": round(time.monotonic() - self.created, 2),
        }


class NotifyBus:
    """通知队列：进队、过期出队、总开关过滤、上限堆叠。"""

    def __init__(self, ttl=DEFAULT_TTL, max_items=MAX_ITEMS):
        self._lock = threading.Lock()
        self._items = []
        self._seq = itertools.count(1)
        self._enabled = True
        self._ttl = ttl
        self._max_items = max_items

    def set_enabled(self, enabled):
        """总开关：关闭时清空并丢弃后续通知；开启后恢复。"""
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._items.clear()

    def is_enabled(self):
        with self._lock:
            return self._enabled

    def push(self, text, level="success"):
        """入队一条通知；总开关关闭时丢弃，返回 None。

        level: success / error / warning
        """
        text = str(text or "").strip()
        if not text:
            return None
        now = time.monotonic()
        with self._lock:
            if not self._enabled:
                return None
            self._prune_locked(now)
            notice = Notice(next(self._seq), text, level, now, self._ttl)
            self._items.append(notice)
            if len(self._items) > self._max_items:
                self._items.pop(0)
            return notice

    def active(self):
        """返回当前活跃通知列表（旧 → 新），已过期的自动出队。"""
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            return [n.as_dict() for n in self._items]

    def clear(self):
        with self._lock:
            self._items.clear()

    def _prune_locked(self, now):
        self._items = [n for n in self._items if not n.is_expired(now)]


_bus = None


def get_notify_bus():
    """全局通知总线单例。"""
    global _bus
    if _bus is None:
        _bus = NotifyBus()
    return _bus


__all__ = ["NotifyBus", "Notice", "get_notify_bus", "DEFAULT_TTL", "MAX_ITEMS"]
