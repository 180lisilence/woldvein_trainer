#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
woldvein Trainer v0.5.1 — NPC 受控操作模块

功能说明：
    针对游戏内实时城市 NPC（LCityNpc，位于 city.m_lCityNpcMgr.m_tbAllNpcs）
    提供枚举、详情探查与受控动作。所有写动作在 Lua 侧做「方法存在性判断 +
    pcall 保护」：方法缺失或对象不可用时返回 ``[不支持]`` / ``[失败]``，
    不会盲调不存在的接口。

已静态核实的实体方法（依据逆向 city_npc.lua / city_npc_manager.lua）：
    读取：GetID / GetRole / GetActor / GetWorldPosition / GetCurDir /
          GetCareer / IsWorking / IsChatting / GetCurActionName /
          GetHobbies / GetOccupiedBuilding / GetIcon
    动作：SetWorldPosition(x,y,z) / Move(x,y,z) / MoveArray(tab) /
          SetWorldRotation(p,y,r) / SetVisible(bool) /
          SetHomeWO / SetOfficeWO / SetHomeAndOffice /
          OccupyBuilding / ReleaseOccupiedBuilding /
          Manager:DestroyNpc(npc) / Manager:GetNpcByID(id)

未核实 / 边界：
    - 游戏内没有官方 SetCareer：职业为直写字段（npc.Career），AI 调度回合
      可能回填，返回文案已提示。
    - 头顶气泡：可经 city:GetChatManager():AddChat(npc, 文字) 推送自填内容，
      一次性气泡约 5 秒消失，不写进对话树。
    - 点击 NPC 弹出的对话面板 / 谋士交谈台词由配置表与本地化驱动，外部
      修改器无法替换原文；性格反应闲聊同理。
    - 资源型 NPC（g_LNPCManager.npcs）只做只读展示，不参与写动作。

返回值语义：沿用 execute_lua_safe —— ``(success, result)``。
"""
import os
import re
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.lua_engine import execute_lua_safe
from src.input_validator import validate_int, validate_float
from src.logger import log, log_success, log_error, log_warning
from src.constants import LUA_TIMEOUT, LUA_TIMEOUT_LONG

# 坐标/朝向的安全范围（世界坐标量级，避免超大数把实体甩出地图）
_COORD_MIN = -100000.0
_COORD_MAX = 100000.0
_ROT_MIN = -360.0
_ROT_MAX = 360.0
# 头顶气泡单次喊话字数上限（避免超长文本把气泡撑爆）
_SAY_MAX_LEN = 120


# ============================================================
# 共享 Lua 片段
# ============================================================

# NPC 管理器解析 + 实体查找 + 位置读取（各脚本拼接复用）
_LUA_NPC_CORE = r"""
local function __resolve_city()
    local city = nil
    if g_CityManager and g_CityManager.GetActiveCity then
        local okc, c = pcall(function() return g_CityManager:GetActiveCity() end)
        if okc then city = c end
    end
    if not city and g_CityManager then city = g_CityManager.m_lActiveCity end
    return city
end

local function __resolve_npc()
    local city = __resolve_city()
    local mgr = nil
    local src = nil
    if city then
        mgr = city.m_lCityNpcMgr
        if not mgr and city.GetNpcManager then
            local okg, g = pcall(function() return city:GetNpcManager() end)
            if okg then mgr = g end
        end
        if mgr then src = "CityNpcMgr" end
    end
    if not mgr and g_LNPCManager then mgr, src = g_LNPCManager, "LNPCManager" end
    if not mgr and g_LSightSeeingNPCMgr then
        mgr, src = g_LSightSeeingNPCMgr, "SightSeeingNPCMgr"
    end
    if not mgr then
        local diag = "g_CityManager=" .. type(g_CityManager)
            .. " g_LNPCManager=" .. type(g_LNPCManager)
            .. " g_LSightSeeingNPCMgr=" .. type(g_LSightSeeingNPCMgr)
        return nil, nil, nil, "[失败] 未找到可用 NPC 管理器（需先进入有活跃城市的存档） " .. diag
    end
    local tbl = mgr.m_tbAllNpcs or mgr.tabNpcs or mgr.npcs or mgr.tbRoles
    return mgr, tbl, src, nil
end

local function __find_npc(mgr, tbl, sid)
    if type(tbl) ~= "table" then return nil end
    local nid = tonumber(sid)
    if nid ~= nil and tbl[nid] ~= nil then return tbl[nid] end
    for k, v in pairs(tbl) do
        if tostring(k) == tostring(sid) then return v end
    end
    if mgr.GetNpcByID and nid ~= nil then
        local ok, v = pcall(function() return mgr:GetNpcByID(nid) end)
        if ok and v ~= nil then return v end
    end
    return nil
end

local function __npc_pos(npc)
    if type(npc) ~= "table" then return nil end
    if npc.GetWorldPosition then
        local ok, x, y, z = pcall(function() return npc:GetWorldPosition() end)
        if ok and x ~= nil then return x, y, z end
    end
    return nil
end

local function __npc_brief(npc)
    if type(npc) ~= "table" then return "<非实体>" end
    local name = npc.Name
    if npc.GetName then
        local okn, v = pcall(function() return npc:GetName() end)
        if okn and v ~= nil then name = v end
    end
    return tostring(name ~= nil and name or "<未命名>")
end
"""

# 1. 枚举列表（实时实体优先，补 m_tbAllNpcs 字段兜底）
LUA_NPC_LIST = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local lines = {}
    local count = 0
    if type(tbl) == "table" then
        for id, npc in pairs(tbl) do
            count = count + 1
            if count <= 50 then
                local parts = {"id=" .. tostring(id)}
                if type(npc) == "table" then
                    local name = npc.Name
                    if npc.GetName then
                        local okn, v = pcall(function() return npc:GetName() end)
                        if okn and v ~= nil then name = v end
                    end
                    if name ~= nil then table.insert(parts, "name=" .. tostring(name)) end
                    if npc.Age ~= nil then table.insert(parts, "age=" .. tostring(npc.Age)) end
                    if npc.Gender ~= nil then table.insert(parts, "gender=" .. tostring(npc.Gender)) end
                    local career = npc.Career
                    if npc.GetCareer then
                        local okc, v = pcall(function() return npc:GetCareer() end)
                        if okc and v ~= nil then career = v end
                    end
                    if career ~= nil and career ~= "" then
                        table.insert(parts, "career=" .. tostring(career))
                    end
                    if npc.LogicState ~= nil and npc.LogicState ~= "" then
                        table.insert(parts, "state=" .. tostring(npc.LogicState))
                    end
                    if npc.IsWorking then
                        local okw, w = pcall(function() return npc:IsWorking() end)
                        if okw and w then table.insert(parts, "working=1") end
                    end
                    if npc.IsChatting then
                        local okt, c = pcall(function() return npc:IsChatting() end)
                        if okt and c then table.insert(parts, "chatting=1") end
                    end
                    local x, y, z = __npc_pos(npc)
                    if x ~= nil then
                        table.insert(parts, ("pos=%.1f,%.1f,%.1f"):format(x, y or 0, z or 0))
                    end
                end
                table.insert(lines, "  " .. table.concat(parts, ", "))
            end
        end
    end
    table.insert(lines, 1, "NPC总数: " .. tostring(count) .. " (显示前50个)  来源=" .. tostring(src))
    return table.concat(lines, "\n")
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 2. 单个 NPC 详情（字段 + 方法清单 + 岗位/爱好/位置）
LUA_NPC_INSPECT = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end

    local lines = {"=== NPC 详情 来源=" .. tostring(src) .. " ==="}
    local scalar = {"Name", "Age", "Gender", "Career", "ImplicitCareer", "Icon",
                    "CurActionName", "LogicState", "bArrived",
                    "szWorkBuildingId", "szTargetBuildingId",
                    "BirthTime", "LastTileX", "LastTileY",
                    "m_HomeWOUUID", "m_OfficeWOUUID"}
    for _, k in ipairs(scalar) do
        local v = npc[k]
        if v ~= nil then table.insert(lines, "  " .. k .. " = " .. tostring(v)) end
    end
    if npc.GetCareer then
        local okc, ca = pcall(function() return npc:GetCareer() end)
        if okc and ca ~= nil then table.insert(lines, "  GetCareer() = " .. tostring(ca)) end
    end
    if npc.IsWorking then
        local okw, w = pcall(function() return npc:IsWorking() end)
        if okw then table.insert(lines, "  IsWorking() = " .. tostring(w)) end
    end
    if npc.IsChatting then
        local okt, c = pcall(function() return npc:IsChatting() end)
        if okt then table.insert(lines, "  IsChatting() = " .. tostring(c)) end
    end
    do
        local okh, hobbies = pcall(function() return npc:GetHobbies() end)
        if okh and type(hobbies) == "table" then
            local tb = {}
            for _, h in pairs(hobbies) do table.insert(tb, tostring(h)) end
            table.insert(lines, "  Hobbies = [" .. table.concat(tb, ", ") .. "]")
        end
    end
    do
        local okb, occupied = pcall(function() return npc:GetOccupiedBuilding() end)
        if okb and type(occupied) == "table" then
            local tb = {}
            for nType, info in pairs(occupied) do
                table.insert(tb, tostring(nType) .. "=" .. tostring(info))
            end
            table.insert(lines, "  OccupiedBuildings = {" .. table.concat(tb, ", ") .. "}")
        end
    end
    local x, y, z = __npc_pos(npc)
    if x ~= nil then
        table.insert(lines, ("  位置 = %.2f, %.2f, %.2f"):format(x, y or 0, z or 0))
    end

    -- 方法清单（函数类型键），供真机核对可用动作
    local methods = {}
    for k, v in pairs(npc) do
        if type(v) == "function" then table.insert(methods, k) end
    end
    table.sort(methods)
    table.insert(lines, "  可用方法 = [" .. table.concat(methods, ", ") .. "]")
    return table.concat(lines, "\n")
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 3. 传送（SetWorldPosition，官方方法）
LUA_NPC_TELEPORT = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    if not npc.SetWorldPosition then
        return "[不支持] 当前实体没有 SetWorldPosition 方法"
    end
    local oks, callErr = pcall(function() npc:SetWorldPosition(__X__, __Y__, __Z__) end)
    if not oks then return "[错误] 传送失败: " .. tostring(callErr) end
    local nx, ny, nz = __npc_pos(npc)
    local pos = nx ~= nil and ("%.2f, %.2f, %.2f"):format(nx, ny or 0, nz or 0) or "位置回读失败"
    return "[成功] 已传送 NPC " .. __npc_brief(npc) .. " 到 " .. pos
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 4. 寻路移动（Move，沿导航网格走向目标；可能被 AI 状态覆盖）
LUA_NPC_MOVE = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    if not npc.Move then
        return "[不支持] 当前实体没有 Move 方法"
    end
    local oks, callErr = pcall(function() npc:Move(__X__, __Y__, __Z__) end)
    if not oks then return "[错误] 移动失败: " .. tostring(callErr) end
    return "[成功] 已指令 NPC " .. __npc_brief(npc) .. " 走向 (__X__, __Y__, __Z__)（寻路移动，AI 可能改派）"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 5. 朝向旋转
LUA_NPC_ROTATE = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    if not npc.SetWorldRotation then
        return "[不支持] 当前实体没有 SetWorldRotation 方法"
    end
    local oks, callErr = pcall(function() npc:SetWorldRotation(__P__, __YAW__, __R__) end)
    if not oks then return "[错误] 朝向设置失败: " .. tostring(callErr) end
    return "[成功] 已设置 NPC " .. __npc_brief(npc) .. " 朝向"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 6. 显隐
LUA_NPC_VISIBLE = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    if not npc.SetVisible then
        return "[不支持] 当前实体没有 SetVisible 方法"
    end
    local oks, callErr = pcall(function() npc:SetVisible(__VISIBLE__) end)
    if not oks then return "[错误] 显隐设置失败: " .. tostring(callErr) end
    return "[成功] 已设置 NPC " .. __npc_brief(npc) .. " 显隐=__VISIBLE__"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 7. 改职业（直写字段，无官方 SetCareer；AI 调度可能回填）
LUA_NPC_SET_CAREER = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    npc.Career = "__CAREER__"
    if npc.SetCurActionName then
        pcall(function() npc:SetCurActionName("") end)
    end
    return "[成功] 已直写 NPC " .. __npc_brief(npc) .. " 职业=" .. tostring(npc.Career)
        .. "（无官方 SetCareer，AI 调度回合可能回填）"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 8. 释放占用岗位/建筑
LUA_NPC_RELEASE_BUILDING = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    if not npc.ReleaseOccupiedBuilding then
        return "[不支持] 当前实体没有 ReleaseOccupiedBuilding 方法"
    end
    local devMgr = nil
    if mgr.m_lCity and mgr.m_lCity.GetCityDevelopMgr then
        local okd, d = pcall(function() return mgr.m_lCity:GetCityDevelopMgr() end)
        if okd then devMgr = d end
    end
    local oks, callErr = pcall(function() npc:ReleaseOccupiedBuilding(devMgr) end)
    if not oks then return "[错误] 释放岗位失败: " .. tostring(callErr) end
    return "[成功] 已释放 NPC " .. __npc_brief(npc) .. " 占用的岗位/建筑"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 9. 单个销毁
LUA_NPC_DESTROY = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    if not mgr.DestroyNpc then
        return "[不支持] 管理器没有 DestroyNpc 方法"
    end
    local name = __npc_brief(npc)
    local oks, callErr = pcall(function() mgr:DestroyNpc(npc) end)
    if not oks then return "[错误] 销毁失败: " .. tostring(callErr) end
    return "[成功] 已销毁 NPC " .. name
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 10. 相机定位到 NPC（复用 g_CameraController:SetPosition）
LUA_NPC_FOCUS_CAMERA = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    if not g_CameraController then return "[不支持] 相机控制器 g_CameraController 不可用" end
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    local x, y, z = __npc_pos(npc)
    if x == nil then return "[失败] 读取不到 NPC 位置" end
    if not g_CameraController.SetPosition then
        return "[不支持] 相机控制器没有 SetPosition 方法"
    end
    local oks, callErr = pcall(function()
        g_CameraController:SetPosition(x, y, z, true)
    end)
    if not oks then return "[错误] 相机定位失败: " .. tostring(callErr) end
    return "[成功] 相机已移动到 NPC " .. __npc_brief(npc) .. " 位置"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""

# 11. 头顶气泡喊话（AddChat 推送自填文字，一次性气泡）
LUA_NPC_SAY = _LUA_NPC_CORE + r"""
local ok, err = pcall(function()
    local mgr, tbl, src, fail = __resolve_npc()
    if fail then return fail end
    local npc = __find_npc(mgr, tbl, "__SID__")
    if not npc then return "[失败] 未找到该 ID 的 NPC（先点「探查NPC」核对 ID）" end
    if type(npc) ~= "table" then return "[失败] 该对象不是可操作的 NPC" end
    local city = __resolve_city()
    local chatMgr = nil
    if city and city.GetChatManager then
        local okm, m = pcall(function() return city:GetChatManager() end)
        if okm then chatMgr = m end
    end
    if not chatMgr and g_ChatNameplateManager then chatMgr = g_ChatNameplateManager end
    if not chatMgr then
        return "[不支持] 聊天管理器不可用（需先进入活跃城市）"
    end
    if not chatMgr.AddChat then
        return "[不支持] 聊天管理器没有 AddChat 方法"
    end
    local oks, callErr = pcall(function() chatMgr:AddChat(npc, "__TEXT__") end)
    if not oks then return "[错误] 喊话失败: " .. tostring(callErr) end
    return "[成功] 已让 NPC " .. __npc_brief(npc) .. " 喊话: __TEXT__"
end)
if not ok then return "[错误] " .. tostring(err) end
return err
"""


# ============================================================
# 内部工具
# ============================================================

def _escape_lua_string(value):
    """转义 Lua 字符串字面量，防止引号/反斜杠注入。"""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def _fill(template, **tokens):
    """令牌替换填充（避免 Python ``%`` 格式化撞上 Lua 的 ``%.Nf`` 字面量）。"""
    code = template
    for key, val in tokens.items():
        code = code.replace("__" + key.upper() + "__", str(val))
    return code


def _validate_coord(value, label):
    """坐标浮点校验，返回 (float, ok, msg)。"""
    return validate_float(value, _COORD_MIN, _COORD_MAX, label)


def _validate_rot(value, label):
    """角度浮点校验。"""
    return validate_float(value, _ROT_MIN, _ROT_MAX, label)


def _validate_id(npc_id):
    """NPC ID 校验（数字或非空字符串）。"""
    if npc_id is None:
        return None, False, "NPC ID 不能为空"
    sid = str(npc_id).strip()
    if sid == "":
        return None, False, "NPC ID 不能为空"
    return sid, True, ""


def parse_npc_list(text):
    """解析探查列表文本为下拉候选项（纯函数，可离线测试）。

    输入为 ``list_npcs()`` 返回的多行文本，每行形如：
    ``id=1, name=张三, age=30, career=木匠, pos=...``

    返回 ``[{"id": ..., "name": ..., "career": ..., "label": ...}, ...]``，
    ``label`` 为下拉框展示文本，``id`` 为回传给动作接口的标识。
    """
    items = []
    if not text:
        return items
    for line in str(text).splitlines():
        line = line.strip()
        if not line.startswith("id="):
            continue

        def _field(key):
            m = re.search(key + r"=([^,]*)", line)
            return m.group(1).strip() if m else ""

        sid = _field("id")
        if not sid:
            continue
        name = _field("name") or "<未命名>"
        career = _field("career")
        label = f"#{sid}  {name}"
        if career:
            label += f"（{career}）"
        items.append({"id": sid, "name": name, "career": career, "label": label})
    return items


# ============================================================
# Python 封装函数
# ============================================================

def list_npcs():
    """枚举当前城市 NPC 列表（只读）。"""
    return execute_lua_safe(LUA_NPC_LIST, timeout=LUA_TIMEOUT_LONG)


def inspect_npc(npc_id):
    """查看单个 NPC 的字段、岗位、爱好、位置与可用方法清单。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    code = _fill(LUA_NPC_INSPECT, sid=sid)
    return execute_lua_safe(code, timeout=LUA_TIMEOUT_LONG)


def get_npc_position(npc_id):
    """读取单个 NPC 世界坐标（只读，复用详情脚本的位置段）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    # 复用详情脚本：位置信息已包含在输出中
    code = _fill(LUA_NPC_INSPECT, sid=sid)
    return execute_lua_safe(code, timeout=LUA_TIMEOUT_LONG)


def teleport_npc(npc_id, x, y, z):
    """传送到指定世界坐标（SetWorldPosition）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    px, okx, mx = _validate_coord(x, "X 坐标")
    py, oky, my = _validate_coord(y, "Y 坐标")
    pz, okz, mz = _validate_coord(z, "Z 坐标")
    if not (okx and oky and okz):
        return False, f"[失败] {mx or my or mz}"
    code = _fill(LUA_NPC_TELEPORT, sid=sid, x=px, y=py, z=pz)
    return execute_lua_safe(code)


def move_npc(npc_id, x, y, z):
    """指令 NPC 寻路走向目标坐标（Move）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    px, okx, mx = _validate_coord(x, "X 坐标")
    py, oky, my = _validate_coord(y, "Y 坐标")
    pz, okz, mz = _validate_coord(z, "Z 坐标")
    if not (okx and oky and okz):
        return False, f"[失败] {mx or my or mz}"
    code = _fill(LUA_NPC_MOVE, sid=sid, x=px, y=py, z=pz)
    return execute_lua_safe(code)


def rotate_npc(npc_id, pitch, yaw, roll):
    """设置 NPC 朝向（俯仰/偏航/翻滚，角度制）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    pp, okp, mp = _validate_rot(pitch, "俯仰角")
    py, oky, my = _validate_rot(yaw, "偏航角")
    pr, okr, mr = _validate_rot(roll, "翻滚角")
    if not (okp and oky and okr):
        return False, f"[失败] {mp or my or mr}"
    code = _fill(LUA_NPC_ROTATE, sid=sid, p=pp, yaw=py, r=pr)
    return execute_lua_safe(code)


def set_npc_visible(npc_id, visible):
    """隐藏 / 显示指定 NPC。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    flag = "true" if visible else "false"
    code = _fill(LUA_NPC_VISIBLE, sid=sid, visible=flag)
    return execute_lua_safe(code)


def set_npc_career(npc_id, career):
    """直写 NPC 职业字段（无官方 SetCareer，AI 调度可能回填）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    safe_career = _escape_lua_string(career if career is not None else "")
    code = _fill(LUA_NPC_SET_CAREER, sid=sid, career=safe_career)
    return execute_lua_safe(code)


def release_npc_building(npc_id):
    """释放 NPC 当前占用的岗位/建筑。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    code = _fill(LUA_NPC_RELEASE_BUILDING, sid=sid)
    return execute_lua_safe(code)


def destroy_npc(npc_id):
    """销毁指定 NPC（高危：不可通过刷新恢复，建议先存档）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    code = _fill(LUA_NPC_DESTROY, sid=sid)
    return execute_lua_safe(code)


def focus_camera_on_npc(npc_id):
    """把相机定位到指定 NPC 所在位置。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    code = _fill(LUA_NPC_FOCUS_CAMERA, sid=sid)
    return execute_lua_safe(code)


def say_npc_chat(npc_id, text):
    """让指定 NPC 在头顶气泡喊话自填文字（AddChat，一次性气泡）。"""
    sid, ok, msg = _validate_id(npc_id)
    if not ok:
        return False, f"[失败] {msg}"
    if text is None or str(text).strip() == "":
        return False, "[失败] 喊话内容不能为空"
    content = str(text).strip()
    if len(content) > _SAY_MAX_LEN:
        return False, f"[失败] 喊话内容不能超过 {_SAY_MAX_LEN} 字（当前 {len(content)} 字）"
    safe_text = _escape_lua_string(content)
    code = _fill(LUA_NPC_SAY, sid=sid, text=safe_text)
    return execute_lua_safe(code)
