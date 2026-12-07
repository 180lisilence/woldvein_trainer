"""动作白名单与参数校验（AI 代理动作空间）。

动作映射到修改器既有 ``world_tools`` / Lua 通道；当前为**建议模式**：
Agent 只产出经过校验的动作建议，不直接执行。执行器在真机阶段接入。

校验规则集中在此，避免模型自编参数名 / 越界取值：
    - 动作名必须在白名单内；
    - 必填参数缺失 → 拒绝；
    - 参数类型 / 范围 / 枚举必须符合 schema；
    - 未知参数剔除并记为警告，不带入执行层。
"""

RESOURCE_KEYS = [
    "money", "mineral", "wood", "cloth", "food", "water",
    "salt", "wine", "essence",
]

DISASTER_KINDS = ["natural", "manmade"]

# 动作注册表：动作名 → 说明与参数 schema
# params 内每个参数：type ∈ {int, number, enum, string}；
#   int/number: min / max；enum: values；required: 是否必填
ACTIONS = {
    "add_resource": {
        "label": "增加资源",
        "description": "给指定资源增加一笔数值（对应资源修改通道）。",
        "params": {
            "resource": {
                "type": "enum", "values": RESOURCE_KEYS, "required": True,
                "label": "资源类型",
            },
            "amount": {
                "type": "int", "min": 1, "max": 100_000_000, "required": True,
                "label": "数量",
            },
        },
    },
    "add_reputation": {
        "label": "增加知名度",
        "description": "提升城市知名度 / 声望。",
        "params": {
            "amount": {
                "type": "int", "min": 1, "max": 100_000_000, "required": True,
                "label": "数量",
            },
        },
    },
    "collect_tax": {
        "label": "立即收税",
        "description": "立即征收一次税收（对应收税通道）。",
        "params": {},
    },
    "enable_tax_exempt": {
        "label": "开启免税",
        "description": "开启免税挂钩。",
        "params": {},
    },
    "disable_tax_exempt": {
        "label": "关闭免税",
        "description": "关闭免税挂钩。",
        "params": {},
    },
    "clear_disaster": {
        "label": "清除灾害",
        "description": "清除指定类型的灾害。",
        "params": {
            "kind": {
                "type": "enum", "values": DISASTER_KINDS, "required": True,
                "label": "灾害类型",
            },
        },
    },
    "unlock_industry_chain": {
        "label": "解锁产业链",
        "description": "解锁 / 贯通产业链。",
        "params": {},
    },
    "wait": {
        "label": "等待一步",
        "description": "不执行动作，等待局面自然推进。",
        "params": {},
    },
}


def available_action_names():
    """返回白名单动作名列表。"""
    return list(ACTIONS.keys())


def available_actions_text():
    """生成给模型的动作清单文本（含参数约束）。"""
    lines = ["可用动作清单（action 必须取自下列名称）："]
    for name, spec in ACTIONS.items():
        line = f"- {name}：{spec['label']}。{spec['description']}"
        params = spec.get("params", {})
        if params:
            parts = []
            for pname, pspec in params.items():
                req = "必填" if pspec.get("required") else "可选"
                if pspec["type"] == "enum":
                    parts.append(f"{pname}({req}, 枚举: {'/'.join(pspec['values'])})")
                elif pspec["type"] == "int":
                    parts.append(f"{pname}({req}, 整数 {pspec['min']}~{pspec['max']})")
                else:
                    parts.append(f"{pname}({req}, {pspec['type']})")
            line += "；参数: " + "，".join(parts)
        lines.append(line)
    return "\n".join(lines)


def _coerce_int(value):
    """宽松转整数；无法转换返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def validate_action(obj):
    """校验模型产出的动作 dict。

    参数：
        obj: 模型解析出的 dict，形如
             ``{"thought": "...", "action": "...", "params": {...}}``

    返回：
        ``(decision, issues)`` 元组：
            - decision: 合法时为 ``{"action": ..., "params": {...}}``；
              非法 / 无法解析时为 ``None``。
            - issues: 错误 / 警告字符串列表；首条错误即导致拒绝。
    """
    issues = []

    if not isinstance(obj, dict):
        return None, ["响应不是 JSON 对象"]

    action = obj.get("action")
    if not isinstance(action, str) or not action:
        return None, ["缺少 action 字段或类型非法"]
    if action not in ACTIONS:
        return None, [f"动作 '{action}' 不在白名单内"]

    spec = ACTIONS[action]
    raw_params = obj.get("params") or {}
    if not isinstance(raw_params, dict):
        return None, ["params 必须是对象"]

    params = {}
    schema = spec.get("params", {})

    # 必填 + 类型 / 范围 / 枚举校验
    for pname, pspec in schema.items():
        if pname not in raw_params or raw_params[pname] is None:
            if pspec.get("required"):
                issues.append(f"参数 {pname} 必填缺失")
            continue
        value = raw_params[pname]
        ptype = pspec["type"]

        if ptype == "enum":
            if value not in pspec["values"]:
                issues.append(f"参数 {pname} 取值 '{value}' 不在枚举 "
                              f"{'/'.join(pspec['values'])} 内")
                continue
            params[pname] = value
        elif ptype == "int":
            iv = _coerce_int(value)
            if iv is None:
                issues.append(f"参数 {pname} 必须是整数")
                continue
            if "min" in pspec and iv < pspec["min"]:
                issues.append(f"参数 {pname}={iv} 小于下限 {pspec['min']}")
                continue
            if "max" in pspec and iv > pspec["max"]:
                issues.append(f"参数 {pname}={iv} 大于上限 {pspec['max']}")
                continue
            params[pname] = iv
        else:
            params[pname] = value

    # 剔除未知参数（记警告，不阻断——若已有致命错误仍拒绝）
    for pname in raw_params:
        if pname not in schema:
            issues.append(f"忽略未知参数 {pname}")

    fatal = [x for x in issues if not x.startswith("忽略未知参数")]
    if fatal:
        return None, issues

    return {"action": action, "params": params}, issues
