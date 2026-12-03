"""
woldvein_trainer v0.5.0 — Lua 返回值归一化与错误解析

职责：
    注入器通道返回的 ``(success, result)`` 中，``result`` 可能是：
        - -1            执行失败 / 超时（通道约定）
        - 整数          Lua 布尔/数字
        - 字符串        Lua 文本，或一段 JSON（table 序列化结果）

    本模块在修改器侧把这些异构返回值归一化成稳定结构，供业务层与 UI 使用：
        1. 识别 JSON 对象/数组并还原为 dict/list（D1：table→JSON 递归序列化的消费侧）
        2. 识别 ``{"error":true,...}`` 与 ``[错误] ...`` / ``[失败] ...`` 前缀，
           把完整错误信息保留下来，而不是一律塌缩成 -1（D3：错误信息回传增强）

本模块**不依赖**游戏进程、注入器或任何 Windows API，可在纯离线环境下单元测试。
"""
import json

# 通道约定的失败哨兵值
RESULT_FAILURE = -1

# Lua 文本结果中表示错误/失败的前缀（与 lua_engine.DEFAULT_EXPECT 对齐）
ERROR_PREFIXES = ("[错误]", "[失败]", "[ERROR]")
FAILURE_PREFIXES = ("[失败]",)


def _is_json_object_or_array(text):
    t = text.strip()
    return t.startswith(("{", "[")) and t.endswith(("}", "]"))


def parse_lua_result(result, success=None):
    """把通道返回值归一化为结构化字典。

    参数：
        result: 通道返回的 result（-1 / int / str / 已经解析好的 dict/list）
        success: 可选，通道给出的成功标志；不传时按 result 推断。

    返回：
        dict，字段：
            success (bool)  是否成功
            kind (str)      number / string / object / array / error / failure
            value           归一化后的值（dict / list / number / str；错误时为 None）
            error (str|None)  错误信息；无错误为 None
    """
    # 已经是结构化对象（测试或上层预先解析过）
    if isinstance(result, dict):
        if result.get("error") is True:
            msg = result.get("message") or result.get("msg") or "Lua 执行返回错误对象"
            return {"success": False, "kind": "error", "value": None, "error": str(msg)}
        return {"success": True if success is None else bool(success),
                "kind": "object", "value": result, "error": None}

    if isinstance(result, list):
        return {"success": True if success is None else bool(success),
                "kind": "array", "value": result, "error": None}

    # 通道失败哨兵
    if result == RESULT_FAILURE:
        return {"success": False, "kind": "failure", "value": None,
                "error": "Lua 执行失败或超时（通道返回 -1）"}

    # 数字（含布尔被序列化成 1/0 的情况）
    if isinstance(result, (int, float)) and not isinstance(result, bool):
        ok = bool(success) if success is not None else result > 0
        return {"success": ok, "kind": "number", "value": result, "error": None}

    if isinstance(result, bool):
        return {"success": success if success is not None else result,
                "kind": "number", "value": int(result), "error": None}

    if result is None:
        return {"success": False, "kind": "failure", "value": None,
                "error": "通道未返回结果"}

    text = str(result).strip()

    # JSON 优先：table 经 Lua 端序列化后以 JSON 字符串返回
    if _is_json_object_or_array(text):
        try:
            obj = json.loads(text)
        except (ValueError, TypeError):
            obj = None
        if isinstance(obj, dict):
            if obj.get("error") is True:
                msg = obj.get("message") or obj.get("msg") or obj.get("error_msg") or "Lua 执行返回错误对象"
                return {"success": False, "kind": "error", "value": None, "error": str(msg)}
            return {"success": True if success is None else bool(success),
                    "kind": "object", "value": obj, "error": None}
        if isinstance(obj, list):
            return {"success": True if success is None else bool(success),
                    "kind": "array", "value": obj, "error": None}

    # 文本错误前缀
    for prefix in ERROR_PREFIXES:
        if text.startswith(prefix):
            msg = text[len(prefix):].strip() or text
            kind = "failure" if prefix in FAILURE_PREFIXES else "error"
            return {"success": False, "kind": kind, "value": None, "error": msg}

    # 普通文本
    return {"success": True if success is None else bool(success),
            "kind": "string", "value": text, "error": None}


def is_error(result, success=None):
    """便捷判断：返回值是否为错误/失败。"""
    return not parse_lua_result(result, success)["success"]


def error_message(result, success=None):
    """便捷取错误信息；成功时返回 None。"""
    return parse_lua_result(result, success)["error"]


# --------------------------------------------------------------------------
# 可复用的 Lua 通用 table → JSON 序列化片段（D1 服务端侧）
#
# 用法：在一段 Lua 脚本里先把下面这段片段拼到最前面，再调用
#       `table_to_json(any_table, 3)` 把任意嵌套 table 序列化成 JSON 字符串返回。
#       - depth 参数限制递归深度，超出后输出 "__depth_limit" 占位，避免深表爆栈
#       - visited 表按引用去重，遇到循环引用输出 "__cycle" 占位，避免死循环
# 注意：本片段不依赖 cjson；字符串转义在片段内完成。
# --------------------------------------------------------------------------
LUA_TABLE_JSON_SERIALIZER = r"""
local function _json_escape_str(s)
    s = tostring(s)
    s = s:gsub('\\', '\\\\')
    s = s:gsub('"', '\\"')
    s = s:gsub('\n', '\\n')
    s = s:gsub('\r', '\\r')
    s = s:gsub('\t', '\\t')
    return s
end

local function _json_value(v, depth, visited)
    local t = type(v)
    if t == "boolean" then return v and "true" or "false" end
    if t == "number" then return tostring(v) end
    if t == "string" then return '"' .. _json_escape_str(v) .. '"' end
    if t ~= "table" then return "null" end

    if depth <= 0 then return '"__depth_limit"' end
    if visited[v] then return '"__cycle"' end

    visited[v] = true
    local is_array = true
    local n = 0
    for k, _ in pairs(v) do
        n = n + 1
        if type(k) ~= "number" then is_array = false end
    end

    local parts = {}
    if is_array and n > 0 then
        for i = 1, n do
            parts[#parts + 1] = _json_value(v[i], depth - 1, visited)
        end
        visited[v] = nil
        return "[" .. table.concat(parts, ",") .. "]"
    end

    for k, val in pairs(v) do
        local key = '"' .. _json_escape_str(k) .. '"'
        parts[#parts + 1] = key .. ":" .. _json_value(val, depth - 1, visited)
    end
    visited[v] = nil
    return "{" .. table.concat(parts, ",") .. "}"
end

function table_to_json(tbl, depth)
    return _json_value(tbl, depth or 3, {})
end
"""


__all__ = [
    "parse_lua_result", "is_error", "error_message",
    "RESULT_FAILURE", "ERROR_PREFIXES", "LUA_TABLE_JSON_SERIALIZER",
]
