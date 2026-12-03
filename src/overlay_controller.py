"""
woldvein Trainer v0.5.0 - 游戏内 Overlay 控制模块

Python 端职责：
    - 作为命名管道**服务器**，等待 Overlay DLL（管道客户端）连接
    - 把修改器状态 / 显隐命令推送给 Overlay DLL
    - 管理 Overlay DLL 的注入和卸载

Overlay DLL（injector_core/injector/overlay.c）职责：
    - Hook DX11 SwapChain::Present，渲染 ImGui 界面
    - 作为管道客户端连接本服务器，读取状态文本

协议（与 overlay.c 的 g_statusBuffer 对齐）：
    每条消息一帧，UTF-8 文本，以换行结尾；DLL 读到后整体覆盖状态缓冲。

注意：Overlay 的 ImGui 渲染与 Present Hook 仍为框架实现，需编译 overlay.c
并引入 ImGui 源码；本模块的管道服务器在无 DLL 客户端连接时静默排队，不报错。
"""
import os
import sys
import ctypes
import queue
import threading
from ctypes import wintypes

from .logger import log, log_success, log_error, log_warning

# Overlay DLL 名称
OVERLAY_DLL_NAME = "woldvein_overlay.dll"

# 命名管道名称（与 overlay.c 中一致）
OVERLAY_PIPE_NAME = r"\\.\pipe\woldvein_overlay"

# Win32 管道常量
PIPE_ACCESS_DUPLEX = 0x00000003
PIPE_TYPE_MESSAGE = 0x00000004
PIPE_READMODE_MESSAGE = 0x00000002
PIPE_WAIT = 0x00000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_PIPE_CONNECTED = 535
ERROR_NO_DATA = 232

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateNamedPipeA.restype = wintypes.HANDLE
_kernel32.CreateNamedPipeA.argtypes = [
    wintypes.LPCSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID
]
_kernel32.ConnectNamedPipe.restype = wintypes.BOOL
_kernel32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
_kernel32.DisconnectNamedPipe.restype = wintypes.BOOL
_kernel32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WriteFile.restype = wintypes.BOOL
_kernel32.WriteFile.argtypes = [
    wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID
]


def _build_frame(message):
    """把状态文本打包成一帧（UTF-8，换行结尾）。纯函数，可离线测试。"""
    text = str(message)
    if not text.endswith("\n"):
        text += "\n"
    return text.encode("utf-8", errors="replace")


class OverlayController:
    """游戏内 Overlay 控制器"""

    def __init__(self):
        self._dll_loaded = False
        self._overlay_dll = None
        self._visible = False
        self._msg_queue = queue.Queue(maxsize=64)
        self._server_thread = None
        self._stop = False
        self._connected = False
        self._lock = threading.Lock()

    # ---------- DLL 路径 ----------
    def get_dll_path(self):
        """获取 Overlay DLL 路径"""
        if getattr(sys, "frozen", False):
            base = os.path.dirname(sys.executable)
        else:
            base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base, "dist", OVERLAY_DLL_NAME)

    def is_dll_available(self):
        """检查 Overlay DLL 是否存在"""
        return os.path.exists(self.get_dll_path())

    # ---------- 注入（保留旧接口；实际注入由独立注入器完成） ----------
    def inject(self, pid):
        """注入 Overlay DLL 到游戏进程。返回 (success, message)。"""
        if not self.is_dll_available():
            return False, f"Overlay DLL 不存在: {self.get_dll_path()}"
        try:
            from .injector import inject_dll  # 兼容旧调用路径
            dll_path = self.get_dll_path()
            success, msg = inject_dll(pid, dll_path)
            if success:
                self._dll_loaded = True
                log_success("Overlay DLL 已注入")
            return success, msg
        except Exception as e:
            log_error(f"注入 Overlay DLL 失败: {e}")
            return False, str(e)

    # ---------- 显隐 / 状态 ----------
    def toggle(self):
        """切换 Overlay 显示/隐藏"""
        self._visible = not self._visible
        self._send_state(f"visible={str(self._visible).lower()}")
        return self._visible

    def show(self):
        """显示 Overlay"""
        self._visible = True
        self._send_state("visible=true")

    def hide(self):
        """隐藏 Overlay"""
        self._visible = False
        self._send_state("visible=false")

    def update_status(self, status_text):
        """向 Overlay 发送状态文本（如资源数值摘要）。"""
        self._send_state(status_text)

    # ---------- 管道服务器 ----------
    def _ensure_server(self):
        """惰性启动管道服务器线程（只启动一次）。"""
        with self._lock:
            if self._server_thread is None and not self._stop:
                self._server_thread = threading.Thread(
                    target=self._server_loop, daemon=True, name="overlay-pipe-server"
                )
                self._server_thread.start()

    def _server_loop(self):
        """后台线程：创建管道 → 等待客户端 → 推送排队消息 → 断开后重建。"""
        while not self._stop:
            handle = _kernel32.CreateNamedPipeA(
                OVERLAY_PIPE_NAME.encode("ascii"),
                PIPE_ACCESS_DUPLEX,
                PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT,
                1, 65536, 65536, 0, None
            )
            if not handle or handle == INVALID_HANDLE_VALUE:
                log_warning(f"[Overlay] 创建管道失败: {ctypes.get_last_error()}")
                threading.Event().wait(1.0)
                continue

            # 阻塞等待 Overlay DLL 客户端连接
            connected = (_kernel32.ConnectNamedPipe(handle, None) or
                         ctypes.get_last_error() == ERROR_PIPE_CONNECTED)
            if not connected:
                _kernel32.CloseHandle(handle)
                threading.Event().wait(0.5)
                continue

            self._connected = True
            log_success("[Overlay] DLL 客户端已连接")

            while not self._stop:
                try:
                    frame = self._msg_queue.get(timeout=0.2)
                except queue.Empty:
                    continue

                written = wintypes.DWORD(0)
                ok = _kernel32.WriteFile(
                    handle, frame, len(frame), ctypes.byref(written), None
                )
                if not ok:
                    log_warning(f"[Overlay] 写入失败，等待客户端重连: {ctypes.get_last_error()}")
                    break

            self._connected = False
            _kernel32.DisconnectNamedPipe(handle)
            _kernel32.CloseHandle(handle)

    def _send_state(self, message):
        """把消息入队；服务器线程在客户端连接后推送。"""
        frame = _build_frame(message)
        try:
            self._msg_queue.put_nowait(frame)
        except queue.Full:
            # 队列满：丢弃最旧一帧，保证最新状态能送达
            try:
                self._msg_queue.get_nowait()
                self._msg_queue.put_nowait(frame)
            except queue.Empty:
                pass
        self._ensure_server()
        log(f"[Overlay] 状态更新: {str(message)[:100]}")

    # ---------- 状态查询 ----------
    def is_visible(self):
        return self._visible

    def is_loaded(self):
        return self._dll_loaded

    def is_connected(self):
        """管道是否已有 Overlay 客户端连接（运行时状态）。"""
        return self._connected

    def close(self):
        """停止服务器线程并释放句柄。"""
        self._stop = True
        with self._lock:
            t = self._server_thread
            self._server_thread = None
        if t and t.is_alive():
            t.join(timeout=1.0)


# 全局 Overlay 控制器单例
_overlay_controller = None


def get_overlay_controller():
    """获取全局 Overlay 控制器"""
    global _overlay_controller
    if _overlay_controller is None:
        _overlay_controller = OverlayController()
    return _overlay_controller


__all__ = ["OverlayController", "get_overlay_controller", "OVERLAY_PIPE_NAME", "_build_frame"]
