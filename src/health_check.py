"""
woldvein_trainer v0.5.0 — Hook / 通道健康检查（D4）

把「进程是否在 → DLL 是否已注入 → Lua 通道/Hook 是否真的能响应」
分成三个明确阶段，任一阶段失败都给出可定位的说明，避免静默失效。

离线可测：本模块只做编排，不直接调用 Windows API；探测动作经由注入器客户端，
单测时可注入伪造客户端。
"""
from .injector_client import try_get_client
from .lua_result import parse_lua_result

# 轻量探测脚本：只要 Hook 能把脚本送进主线程并跑通，就应返回 1
PING_CODE = "return 1"
PING_TIMEOUT = 2.0


def health_check():
    """执行一次健康检查。

    返回 dict：
        level:  ok / warn / error
        stage:  injector_missing / process / inject / hook / ready
        detail: 人读说明
        pid:    进程 PID 或 None
        dll_injected: bool
        hook_alive:  bool | None（未到探测阶段为 None）
    """
    client, load_err = try_get_client()
    if client is None:
        return {
            "level": "error", "stage": "injector_missing",
            "detail": f"注入器不可用：{load_err}",
            "pid": None, "dll_injected": False, "hook_alive": None,
        }

    # 阶段 1/2：进程 + DLL（注入器侧检查）
    try:
        base = client.health_check()
    except Exception as e:  # 注入器接口异常也归类为明确错误，不吞掉
        return {
            "level": "error", "stage": "process",
            "detail": f"健康检查调用异常：{e}",
            "pid": None, "dll_injected": False, "hook_alive": None,
        }

    if base["level"] != "ok":
        base.setdefault("hook_alive", None)
        return base

    # 阶段 3：Lua 通道 / Hook 活性探测
    try:
        success, result = client.execute(PING_CODE, PING_TIMEOUT)
        parsed = parse_lua_result(result, success)
        if parsed["success"]:
            return {
                "level": "ok", "stage": "ready",
                "detail": f"进程、DLL 与 Lua Hook 均就绪 (PID={base['pid']})",
                "pid": base["pid"], "dll_injected": True, "hook_alive": True,
            }
        return {
            "level": "warn", "stage": "hook",
            "detail": f"DLL 已加载但 Lua 通道无响应，Hook 可能已脱落：{parsed['error'] or '无返回'}",
            "pid": base["pid"], "dll_injected": True, "hook_alive": False,
        }
    except Exception as e:
        return {
            "level": "warn", "stage": "hook",
            "detail": f"通道探测异常，Hook 状态不确定：{e}",
            "pid": base["pid"], "dll_injected": True, "hook_alive": None,
        }


__all__ = ["health_check", "PING_CODE", "PING_TIMEOUT"]
