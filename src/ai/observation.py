"""统一观测结构（AI 代理感知层）。

把 Lua 通道读到的局面状态归一为统一观测对象：

- 已知字段对齐 ``lua_engine.LUA_GET_STATUS`` 返回；
- 缺失 / 读取失败的字段进 ``missing``，不冒充可信值；
- ``trustworthy=False`` 表示本轮读取不可信（通道失败 / 解析失败），规划层应降权。

本模块不读内存、不调注入器，只做结构归一，便于离线单测。
"""

# 观测字段 → 中文说明（供提示词与诊断使用）
FIELD_LABELS = {
    "money": "资金",
    "mineral": "矿产",
    "wood": "木料",
    "cloth": "布匹",
    "food": "食物",
    "water": "水",
    "population": "人口",
    "salt": "盐",
    "wine": "酒",
    "essence": "精华",
    "happiness": "幸福度",
    "boom_level": "鸿业等级",
    "boom_title": "鸿业称号",
    "prosperity_level": "繁荣度",
    "creative_mode": "创造模式",
}

# 数值型字段（供后续阈值 / 范围判断使用）
NUMERIC_FIELDS = [
    "money", "mineral", "wood", "cloth", "food", "water", "population",
    "salt", "wine", "essence", "happiness", "boom_level", "prosperity_level",
]

# 布尔型字段
BOOL_FIELDS = ["creative_mode"]


class Observation:
    """一轮局面观测的不可变快照。

    属性：
        values:      已读到的字段值（字段名 → 值）
        missing:     本轮未读到的字段名列表
        trustworthy: 本轮读取是否可信
        source:      观测来源标记（lua / cache / offline）
        raw:         原始状态 dict（保留诊断信息）
    """

    def __init__(self, values=None, missing=None, trustworthy=True,
                 source="lua", raw=None):
        self.values = dict(values or {})
        self.missing = list(missing or [])
        self.trustworthy = bool(trustworthy)
        self.source = source
        self.raw = raw or {}

    # ---------- 构造 ----------
    @classmethod
    def from_status(cls, status, success=True, source="lua"):
        """从 ``GameStatusProvider`` / Lua 返回的状态 dict 构造观测。

        参数：
            status: 状态 dict（可能为 None / 空）
            success: 通道本轮是否成功；False 时整体不可信
            source: 来源标记
        """
        status = status if isinstance(status, dict) else {}
        values = {}
        missing = []
        for field in FIELD_LABELS:
            if field in status and status[field] is not None:
                values[field] = status[field]
            else:
                missing.append(field)
        return cls(
            values=values,
            missing=missing,
            trustworthy=bool(success),
            source=source,
            raw=status,
        )

    @classmethod
    def offline_empty(cls):
        """离线空观测（通道不可用时的兜底，整体不可信）。"""
        return cls(missing=list(FIELD_LABELS.keys()), trustworthy=False, source="offline")

    # ---------- 取值 ----------
    def get(self, field, default=None):
        return self.values.get(field, default)

    def has(self, field):
        return field in self.values

    # ---------- 序列化 ----------
    def to_payload(self, mark_missing=True):
        """转成给 LLM 的精简 dict。

        缺失字段按 ``mark_missing`` 决定：
            True  → 缺失字段置 None，并在 ``_missing`` 列出；
            False → 缺失字段直接不出现。
        """
        payload = dict(self.values)
        if mark_missing:
            for field in self.missing:
                payload[field] = None
            payload["_missing"] = list(self.missing)
        payload["_trustworthy"] = self.trustworthy
        return payload

    def to_prompt_lines(self):
        """人类可读的局面行，用于拼接进用户消息。"""
        lines = []
        for field, label in FIELD_LABELS.items():
            if field in self.values:
                lines.append(f"- {label}({field}): {self.values[field]}")
            else:
                lines.append(f"- {label}({field}): 未知")
        if not self.trustworthy:
            lines.append("- 注意：本轮局面读取不可信，决策需谨慎。")
        return lines

    def to_dict(self):
        return {
            "values": self.values,
            "missing": self.missing,
            "trustworthy": self.trustworthy,
            "source": self.source,
        }

    def __repr__(self):
        return f"Observation(values={self.values!r}, missing={self.missing!r}, " \
               f"trustworthy={self.trustworthy})"
