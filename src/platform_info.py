"""
woldvein Trainer - 平台探测与能力位

集中判断当前运行环境（Windows / macOS / Linux）以及各项**依赖平台专有能力**
是否可用，供 GUI 与功能模块统一判断「启用 / 禁用 / 提示原因」。

设计原则：
    - 纯探测，不依赖项目内其它模块，避免循环导入。
    - 能力位只反映「当前宿主平台是否支持该机制」，不代表游戏本身是否可运行。
    - 新增平台专有能力时，在此登记能力位并在调用处读取。

能力位说明（当前实现）：
    - 注入 / Lua 执行通道、内存扫描、全局热键、覆盖层、离线补丁、进程监控
      均为 Windows 专有机制；macOS / Linux 上不可用。
    - 存档只读查看、资源映射、AI 桥接、配置 / 主题 / 历史 / 预设等纯逻辑能力
      与平台无关，不在此处标记禁用。
"""
import os
import sys
import platform

# ---------------------------------------------------------------- 基础平台探测
IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
IS_POSIX = os.name == "posix"


def platform_label() -> str:
    """人类可读的平台名，用于界面展示与诊断日志。"""
    if IS_WINDOWS:
        return "Windows"
    if IS_MACOS:
        return "macOS"
    if IS_LINUX:
        return "Linux"
    return platform.system() or "Unknown"


# ---------------------------------------------------------------- 能力位
# 以下能力当前均依赖 Windows 专有机制；非 Windows 环境统一置为 False。
# 若未来补齐 macOS 注入通道等实现，再按平台分别放开对应位。

INJECT_SUPPORTED = IS_WINDOWS
HOTKEY_SUPPORTED = IS_WINDOWS
MEMORY_SCAN_SUPPORTED = IS_WINDOWS
OVERLAY_SUPPORTED = IS_WINDOWS
OFFLINE_PATCH_SUPPORTED = IS_WINDOWS
PROCESS_MONITOR_SUPPORTED = IS_WINDOWS

# 游戏《平野孤鸿》当前仅发布 Windows 版（Steam AppID 2656540，mac/linux 均为 false）。
# 该标记用于在非 Windows 端明确提示：没有可运行的游戏进程，注入类功能无作用对象。
GAME_HAS_NATIVE_BUILD = IS_WINDOWS


# ---------------------------------------------------------------- 原因文案
_REASON = {
    "inject": "注入与 Lua 执行通道为 Windows 专有，且当前平台无可运行的游戏进程。",
    "hotkey": "全局热键钩子为 Windows 专有机制，当前平台不支持。",
    "memory_scan": "内存扫描依赖 Windows 进程句柄与 ReadProcessMemory，当前平台不支持。",
    "overlay": "游戏内覆盖层依赖 Windows 窗口与管道机制，当前平台不支持。",
    "offline_patch": "离线补丁仅支持 Windows 版 steam_api64.dll，当前平台不支持。",
    "process_monitor": "进程枚举与监控依赖 Windows 进程接口，当前平台不支持。",
}

_CAPABILITY_MAP = {
    "inject": ("INJECT_SUPPORTED", INJECT_SUPPORTED),
    "hotkey": ("HOTKEY_SUPPORTED", HOTKEY_SUPPORTED),
    "memory_scan": ("MEMORY_SCAN_SUPPORTED", MEMORY_SCAN_SUPPORTED),
    "overlay": ("OVERLAY_SUPPORTED", OVERLAY_SUPPORTED),
    "offline_patch": ("OFFLINE_PATCH_SUPPORTED", OFFLINE_PATCH_SUPPORTED),
    "process_monitor": ("PROCESS_MONITOR_SUPPORTED", PROCESS_MONITOR_SUPPORTED),
}


def is_supported(feature: str) -> bool:
    """判断某能力是否可用。未知能力名按可用处理（不误禁）。"""
    entry = _CAPABILITY_MAP.get(feature)
    if entry is None:
        return True
    return bool(entry[1])


def unsupported_reason(feature: str) -> str:
    """返回某能力在当前平台不可用的中文原因；可用时返回空串。"""
    if is_supported(feature):
        return ""
    return _REASON.get(feature, "当前平台不支持该功能。")


def capabilities() -> dict:
    """导出全部能力位，便于诊断面板 / 配置序列化展示。"""
    return {
        "platform": platform_label(),
        "is_windows": IS_WINDOWS,
        "is_macos": IS_MACOS,
        "is_linux": IS_LINUX,
        "game_has_native_build": GAME_HAS_NATIVE_BUILD,
        "features": {
            key: bool(val) for key, (_, val) in _CAPABILITY_MAP.items()
        },
    }


__all__ = [
    "IS_WINDOWS", "IS_MACOS", "IS_LINUX", "IS_POSIX",
    "INJECT_SUPPORTED", "HOTKEY_SUPPORTED", "MEMORY_SCAN_SUPPORTED",
    "OVERLAY_SUPPORTED", "OFFLINE_PATCH_SUPPORTED", "PROCESS_MONITOR_SUPPORTED",
    "GAME_HAS_NATIVE_BUILD",
    "platform_label", "is_supported", "unsupported_reason", "capabilities",
]
