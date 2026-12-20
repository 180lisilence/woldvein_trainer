# -*- coding: utf-8 -*-
"""
woldvein Trainer — 游戏内通知推送通道

背景：
    通知总线 (:mod:`src.notify_bus`) 只负责维护「修改已成功 / 失败 / 提示」队列。
    本模块负责把队列里的条目真正投递到**游戏画面内部**，不再依赖修改器自己的
    外置置顶窗（外置 Tk 窗已被验收否决，保留在 :mod:`src.notify_overlay` 仅作兜底）。

通道分两级：

    1. 气泡通道（bubble，默认 / 保底）：
       复用游戏已验证可用的 ``AddChat`` 头顶气泡。锚点优先取本地玩家
       ``g_ActorManager:GetLocalPlayer()``，取不到再回退当前城市第一个 NPC；
       都没有则返回 ``[不支持]``，静默不报错。

    2. 顶部横幅通道（banner，备选，真机待复测）：
       自挂 ``g_timer`` 帧回调，每帧读全局 ``__trainer_notify``，用游戏内嵌
       ImGui 在画面顶部画通知条。**帧回调在世界场景是否持续触发尚未真机证实**，
       默认不启用；待复测帧时机与中文渲染通过后，再把 pusher 切到 banner。

线程模型：
    :class:`GameNoticePusher` 用后台线程轮询总线，逐条经 Lua 通道投递。
    Lua 执行走 :func:`src.lua_engine.execute_lua_safe`，注入器不可用时返回
    ``(False, -1)``，后台线程静默跳过，不影响修改器其它功能。
"""
import threading

from .lua_engine import execute_lua_safe
from .logger import log_warning
from .notify_bus import get_notify_bus

# 气泡单次字数上限（与 NPC 喊话一致，避免气泡被撑爆）
BUBBLE_MAX_LEN = 120
# 横幅通知在游戏内停留秒数（对应总线 TTL）
BANNER_TTL = 3.5

# 级别 → 文字前缀（气泡为游戏原生渲染、底色不可控，只用前缀区分）
LEVEL_PREFIX = {
    "success": "✓",
    "error": "✗",
    "warning": "!",
}
_VALID_LEVELS = tuple(LEVEL_PREFIX.keys())


def normalize_level(level):
    """级别归一化到 success / error / warning；未知级别回落 warning。"""
    if level in _VALID_LEVELS:
        return level
    return "warning"


def format_notice(text, level, max_len=BUBBLE_MAX_LEN):
    """把总线条目归一化为游戏内展示文本（级别前缀 + 长度截断）。

    纯函数，不触碰 Lua / 总线，可离线单测。
    """
    level = normalize_level(level)
    body = str(text or "").strip()
    if not body:
        return ""
    prefix = LEVEL_PREFIX[level]
    rendered = f"{prefix} {body}"
    if len(rendered) > max_len:
        rendered = rendered[: max_len - 1] + "…"
    return rendered


def _escape_lua_string(value):
    """转义 Lua 字符串字面量，防止引号 / 反斜杠注入。"""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


# --------------------------------------------------------------------------
# 气泡通道：AddChat 头顶气泡（玩家优先，首个 NPC 回退）
# --------------------------------------------------------------------------

LUA_PUSH_BUBBLE = r"""
local ok, err = pcall(function()
    local text = "__TEXT__"
    local level = "__LEVEL__"

    local city = nil
    if g_CityManager and g_CityManager.GetActiveCity then
        local okc, c = pcall(function() return g_CityManager:GetActiveCity() end)
        if okc then city = c end
    end
    if not city and g_CityManager then city = g_CityManager.m_lActiveCity end

    local anchor = nil
    -- 1) 本地玩家
    if g_ActorManager and g_ActorManager.GetLocalPlayer then
        local okp, p = pcall(function() return g_ActorManager:GetLocalPlayer() end)
        if okp and p ~= nil then anchor = p end
    end
    -- 2) 回退当前城市第一个 NPC
    if not anchor then
        local mgr = nil
        if city then
            mgr = city.m_lCityNpcMgr
            if not mgr and city.GetNpcManager then
                local okg, g = pcall(function() return city:GetNpcManager() end)
                if okg then mgr = g end
            end
        end
        if mgr then
            local tbl = mgr.m_tbAllNpcs or mgr.tabNpcs or mgr.npcs or mgr.tbRoles
            if type(tbl) == "table" then
                for _, v in pairs(tbl) do anchor = v; break end
            end
        end
    end
    if not anchor then return "[不支持] 找不到可挂载的角色（需先进入存档场景）" end

    local chatMgr = nil
    if city and city.GetChatManager then
        local okm, m = pcall(function() return city:GetChatManager() end)
        if okm then chatMgr = m end
    end
    if not chatMgr and g_ChatNameplateManager then chatMgr = g_ChatNameplateManager end
    if not chatMgr then return "[不支持] 聊天管理器不可用" end
    if not chatMgr.AddChat then return "[不支持] 聊天管理器没有 AddChat 方法" end

    local oks, callErr = pcall(function() chatMgr:AddChat(anchor, text) end)
    if not oks then return "[错误] 气泡推送失败: " .. tostring(callErr) end
    return "[成功] 游戏内通知已推送(" .. level .. ")"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""


def push_bubble(text, level):
    """把一条通知推到游戏内气泡通道。返回 execute_lua_safe 的 (success, result)。"""
    level = normalize_level(level)
    rendered = format_notice(text, level)
    if not rendered:
        return False, "[失败] 通知内容为空"
    code = (LUA_PUSH_BUBBLE
            .replace("__TEXT__", _escape_lua_string(rendered))
            .replace("__LEVEL__", level))
    return execute_lua_safe(code)


# --------------------------------------------------------------------------
# 顶部横幅通道：原生 ImGui 帧回调（备选，帧回调世界场景待真机复测）
# --------------------------------------------------------------------------

# 级别 → ImGui 背景色 (r, g, b, a)，0~1
_BANNER_BG = {
    "success": (0.03, 0.76, 0.38, 0.92),
    "error": (0.98, 0.32, 0.32, 0.92),
    "warning": (0.98, 0.62, 0.23, 0.92),
}

LUA_BANNER_INIT = r"""
local ok, err = pcall(function()
    if not g_timer then return "[不支持] g_timer 不可用" end
    if not ImGui then return "[不支持] ImGui 绑定不可用" end
    __trainer_notify = __trainer_notify or { text = "", level = "success", until = 0, _timer_id = nil }

    if __trainer_notify._timer_id then
        pcall(function() g_timer:Close(__trainer_notify._timer_id) end)
    end

    local BG = {
        success = ImVec4:new_local(0.03, 0.76, 0.38, 0.92),
        error   = ImVec4:new_local(0.98, 0.32, 0.32, 0.92),
        warning = ImVec4:new_local(0.98, 0.62, 0.23, 0.92),
    }

    local function draw()
        local n = __trainer_notify
        if not n or n.text == "" then return 1 end
        local now = g_Time and g_Time:GetCurTime() or 0
        if now > (n.until or 0) then n.text = ""; return 1 end

        local bg = BG[n.level] or BG.warning
        ImGui.SetNextWindowPos(ImVec2:new_local(24, 24), ImGuiCond_Always)
        ImGui.PushStyleColor(ImGuiCol_WindowBg, bg)
        ImGui.Begin("__trainer_banner__", nil, ImGuiWindowFlags_NoTitleBar)
        ImGui.Text(util.a2u8(n.text))
        ImGui.End()
        ImGui.PopStyleColor()
        return 1  -- 返回 1：帧定时器循环继续
    end

    local id = g_timer:RegistFrameMoveTimer(1, 0, draw)
    __trainer_notify._timer_id = id
    return "[成功] 横幅帧回调已注册"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

LUA_BANNER_UPDATE = r"""
local ok, err = pcall(function()
    __trainer_notify = __trainer_notify or { text = "", level = "success", until = 0, _timer_id = nil }
    __trainer_notify.text = "__TEXT__"
    __trainer_notify.level = "__LEVEL__"
    local now = g_Time and g_Time:GetCurTime() or 0
    __trainer_notify.until = now + __TTL__
    return "[成功] 横幅通知已更新(" .. __trainer_notify.level .. ")"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""


def init_banner():
    """注册横幅帧回调（幂等：重复调用会先关闭旧定时器）。真机复测前不默认调用。"""
    return execute_lua_safe(LUA_BANNER_INIT)


def push_banner(text, level):
    """把一条通知写入横幅全局变量；需先 :func:`init_banner` 注册帧回调。"""
    level = normalize_level(level)
    rendered = format_notice(text, level)
    if not rendered:
        return False, "[失败] 通知内容为空"
    code = (LUA_BANNER_UPDATE
            .replace("__TEXT__", _escape_lua_string(rendered))
            .replace("__LEVEL__", level)
            .replace("__TTL__", str(BANNER_TTL)))
    return execute_lua_safe(code)


# --------------------------------------------------------------------------
# 总线轮询推送器
# --------------------------------------------------------------------------

class GameNoticePusher:
    """后台轮询通知总线，把新条目逐条投递到游戏内通道。

    channel:
        ``"bubble"`` —— 气泡通道（默认，真机已验证锚点链路）
        ``"banner"`` —— 顶部横幅通道（备选，帧回调待复测）
    """

    def __init__(self, bus=None, channel="bubble", poll_ms=500):
        self._bus = bus or get_notify_bus()
        self._channel = channel if channel in ("bubble", "banner") else "bubble"
        self._poll_ms = poll_ms
        self._thread = None
        self._stop = threading.Event()
        self._pushed = set()
        self._lock = threading.Lock()

    # ---------------- 生命周期 ----------------
    def start(self):
        """启动后台轮询；重复调用幂等。"""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="game-notice-pusher"
        )
        self._thread.start()

    def stop(self):
        """停止轮询并清空已推送记录。"""
        self._stop.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=1.0)
        self._thread = None
        with self._lock:
            self._pushed.clear()

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    # ---------------- 轮询 ----------------
    def _poll_loop(self):
        while not self._stop.is_set():
            try:
                self._flush_once()
            except Exception as e:  # 后台轮询不得抛出打断线程
                log_warning(f"[游戏内通知] 轮询异常: {e}")
            self._stop.wait(self._poll_ms / 1000.0)

    def _flush_once(self):
        items = self._bus.active()
        if not items:
            return
        for it in items:
            nid = it.get("id")
            with self._lock:
                if nid in self._pushed:
                    continue
                self._pushed.add(nid)
            self._deliver(str(it.get("text") or ""), normalize_level(it.get("level")))

    def _deliver(self, text, level):
        if self._channel == "banner":
            return push_banner(text, level)
        return push_bubble(text, level)


__all__ = [
    "GameNoticePusher", "push_bubble", "push_banner", "init_banner",
    "format_notice", "normalize_level", "LEVEL_PREFIX",
    "BUBBLE_MAX_LEN", "BANNER_TTL",
]
