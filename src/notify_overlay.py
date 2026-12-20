# -*- coding: utf-8 -*-
"""游戏外置顶通知横幅窗（Overlay 通知栏降级实现）。

背景：
    游戏内部 Present Hook 叠加层受图形后端（D3D11 / OpenGL 未真机确认）、
    ImGui 源码与双后端验证链路制约，暂不具备一次做稳的条件。本模块先以
    **外部置顶透明窗**把通知横幅落到画面上：从 :mod:`src.notify_bus` 拉活跃
    队列，按成功 / 错误 / 警告三色渲染，顶部居中堆叠，TTL 过期自动消失。

线程模型：
    Tkinter 控件只能在创建它的主线程操作。本控制器由主界面在主线程构造，
    轮询通过 ``root.after`` 驱动，不在后台线程触碰任何控件。

数据 / 渲染分离：
    :func:`collect_active` 只做队列快照派生，不依赖 Tkinter，可供离线单测；
    窗口渲染逻辑集中在 :class:`NotifyOverlay`。
"""
import ctypes
from ctypes import wintypes

from .notify_bus import get_notify_bus

# 横幅配色（浮在游戏画面上，固定深色卡片 + 左侧彩条，不跟随修改器主题）
LEVEL_STYLE = {
    "success": {"bar": "#07C160", "text": "#eafff3", "tag": "成功"},
    "error": {"bar": "#fa5151", "text": "#ffeaea", "tag": "失败"},
    "warning": {"bar": "#fa9d3b", "text": "#fff4e6", "tag": "提示"},
}
_DEFAULT_STYLE = LEVEL_STYLE["warning"]

# 横幅窗外观
_BANNER_WIDTH = 340
_CARD_PAD = 10
_GAP = 8
_TOP_OFFSET = 24
_POLL_MS = 400

_user32 = ctypes.WinDLL("user32", use_last_error=True)


def collect_active(bus=None):
    """取当前活跃通知快照（旧 → 新），归一化为渲染条目列表。

    纯函数，不触碰 Tkinter。空总线 / 开关关闭时返回空列表。
    """
    bus = bus or get_notify_bus()
    if not bus.is_enabled():
        return []
    items = bus.active()
    out = []
    for it in items:
        level = it.get("level") if it.get("level") in LEVEL_STYLE else "warning"
        out.append({
            "id": it.get("id"),
            "text": str(it.get("text") or ""),
            "level": level,
        })
    return out


def _find_game_window_rect(process_name):
    """取前台可见窗口矩形作为游戏窗口；取不到返回 None。

    横幅只需对齐当前前台窗口顶部；游戏处于前台时即目标窗口。
    返回 (left, top, width, height)。
    """
    fg = _user32.GetForegroundWindow()
    rect = wintypes.RECT()
    if fg and _user32.GetWindowRect(fg, ctypes.byref(rect)):
        return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
    return None


class NotifyOverlay:
    """置顶横幅通知窗控制器。"""

    def __init__(self, root, game_process_name=""):
        self._root = root
        self._game_process_name = game_process_name
        self._win = None
        self._card_frame = None
        self._after_id = None
        self._running = False

    # ---------------- 生命周期 ----------------
    def start(self):
        """启用横幅窗并启动轮询。重复调用幂等。"""
        if self._running:
            return
        self._running = True
        self._ensure_window()
        self._schedule()

    def stop(self):
        """停用横幅窗并销毁窗口。"""
        self._running = False
        if self._after_id is not None:
            try:
                self._root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None
            self._card_frame = None

    def is_running(self):
        return self._running

    # ---------------- 窗口构建 ----------------
    def _ensure_window(self):
        import tkinter as tk
        if self._win is not None:
            return
        win = tk.Toplevel(self._root)
        win.overrideredirect(True)               # 无边框
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", "#010101")
        except Exception:
            pass
        win.configure(bg="#010101")
        win.resizable(False, False)
        # 不接收焦点：禁止弹窗抢注
        try:
            win.attributes("-toolwindow", True)
        except Exception:
            pass
        self._win = win
        self._card_frame = tk.Frame(win, bg="#010101")
        self._card_frame.pack(fill=tk.BOTH, expand=True)

    def _schedule(self):
        if not self._running:
            return
        self._refresh()
        self._after_id = self._root.after(_POLL_MS, self._schedule)

    # ---------------- 渲染 ----------------
    def _refresh(self):
        if not self._running or self._win is None:
            return
        import tkinter as tk
        items = collect_active()

        # 清掉旧卡片
        for child in self._card_frame.winfo_children():
            child.destroy()

        if not items:
            self._win.withdraw()
            return

        self._win.deiconify()
        self._position()

        for idx, item in enumerate(items):
            style = LEVEL_STYLE.get(item["level"], _DEFAULT_STYLE)
            card = tk.Frame(self._card_frame, bg="#222326", padx=_CARD_PAD, pady=8)
            card.pack(fill=tk.X, padx=0, pady=(0 if idx == 0 else _GAP))

            bar = tk.Frame(card, bg=style["bar"], width=4)
            bar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, _CARD_PAD))

            text = tk.Label(
                card, text=item["text"], anchor="w", justify=tk.LEFT,
                bg="#222326", fg=style["text"], font=("微软雅黑", 10),
                wraplength=_BANNER_WIDTH - 40,
            )
            text.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _position(self):
        """横幅贴目标窗口顶部居中；取不到窗口则屏幕顶部居中。"""
        if self._win is None:
            return
        rect = _find_game_window_rect(self._game_process_name)
        self._win.update_idletasks()
        w = self._win.winfo_reqwidth() or _BANNER_WIDTH
        h = self._win.winfo_reqheight()
        if rect:
            left, top, rw, _rh = rect
            x = left + max(0, (rw - w) // 2)
            y = top + _TOP_OFFSET
        else:
            sw = self._win.winfo_screenwidth()
            x = (sw - w) // 2
            y = _TOP_OFFSET
        self._win.geometry(f"+{x}+{y}")
