#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
woldvein Trainer v0.5.1 — 存档正文字段映射（只读）

依据：
- Lua dump ``gameplay/block/block_define.lua`` 的 ``block_define.SOURCE`` 资源枚举；
- 真机存档 ``tbObjInfos`` 中 ``CID = tbCollectorKeyList 下标 + 1`` 的对应关系（已核对）。

本模块只做**离线只读提取**：把解码后的正文 JSON（见 ``save_codec.parse_body``）
整理成可读的时间 / 环境 / 资源摘要。不提供写回接口；写回前必须备份存档并真机验证。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# 资源 SourceID -> 中文名（来源：block_define.SOURCE，GBK 注释核实）
SOURCE: Dict[int, str] = {
    1: "金钱", 2: "矿物", 3: "木材", 4: "衣物", 5: "食物", 6: "水",
    7: "当前人口", 8: "人口上限", 9: "贷款", 10: "饥荒", 11: "繁荣度",
    12: "临时人口", 13: "流民", 14: "流民上限", 15: "知名度", 16: "当前士兵",
    17: "士兵上限", 18: "临时士兵", 19: "盐", 20: "酒", 21: "匠人",
    22: "学者", 23: "匠人上限", 24: "学者上限", 25: "精华", 26: "盐荒",
}

# CID -> (collector 键名, 中文角色)；仅登记已在真机存档中核实过的模块
CID_ROLE: Dict[int, tuple] = {
    3: ("LEnvironmentMgr", "环境/天气/灾害"),
    11: ("LTimeManager", "游戏内时间"),
    12: ("LTaxManager", "税务累计"),
    17: ("PostManager", "摊位/经营资源(未入库)"),
    19: ("LBuildSerializationCollector", "建筑/世界对象"),
    33: ("LOfficeManager", "名臣/顾问"),
    50: ("LAdviserCardManager", "顾问卡牌"),
    53: ("LTalentManager", "天赋"),
    60: ("LCityRankManager", "城市排行/外城资源"),
    61: ("LWorld", "世界/玩家信息"),
    64: ("LBlockSerializationCollector", "地块基础资源(主城营地)"),
}


def _find_obj(ser: Dict[str, Any], cid: int) -> Optional[Dict[str, Any]]:
    """按 CID 取首个对象的 tbData。"""
    for obj in ser.get("tbObjInfos", []):
        if obj.get("CID") == cid:
            return obj.get("tbData", {}) or {}
    return None


def _source_map(raw: Any) -> Dict[int, float]:
    """归一化资源表：兼容旧档数组（下标 i 对应 SourceID i+1）与新档字典（字符串/数字键）。"""
    out: Dict[int, float] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                sid = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[sid] = v
    elif isinstance(raw, list):
        for i, v in enumerate(raw):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[i + 1] = v
    return out


def _camp_base_source(block_data: Dict[str, Any]) -> Dict[int, float]:
    """从 LBlockSerializationCollector 中取营地(主城)地块的 m_tbSource。"""
    bases: List[Dict[str, Any]] = []
    tb = block_data.get("tbBaseData")
    if isinstance(tb, dict):
        bases.append(tb)
    elif isinstance(tb, list):
        bases.extend(x for x in tb if isinstance(x, dict))
    for base in bases:
        source = base.get("m_tbSource")
        if source:
            return _source_map(source)
    return {}


def extract_resources(ser: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """提取自身资源。

    优先取 CID 64 营地地块 ``m_tbSource``；缺失项用 CID 17 PostManager
    ``m_unstorage`` 兜底（两者在真机存档中互为镜像，数组/字典两种格式均兼容）。
    """
    merged: Dict[int, float] = {}
    camp = _find_obj(ser, 64)
    if camp:
        merged.update(_camp_base_source(camp))
    post = _find_obj(ser, 17)
    if post:
        for sid, val in _source_map(post.get("m_unstorage")).items():
            # 营地基础为 0/缺失时，用摊位经营库存兜底；非零冲突以营地为准
            if merged.get(sid, 0) in (0, None):
                merged[sid] = val

    return {
        sid: {"name": SOURCE.get(sid, "未知资源%d" % sid), "value": val}
        for sid, val in sorted(merged.items())
    }


def extract_time(ser: Dict[str, Any]) -> Dict[str, Any]:
    """提取游戏内时间（CID 11 LTimeManager）。"""
    td = _find_obj(ser, 11) or {}
    keys = ("m_nYear", "m_nMonth", "m_nDay", "m_nSeason", "m_nHour",
            "m_nCurTime", "m_nTimeSpeed", "m_nDayStamp")
    return {k: td.get(k) for k in keys if k in td}


def extract_env(ser: Dict[str, Any]) -> Dict[str, Any]:
    """提取环境/天气/灾害（CID 3 LEnvironmentMgr）。"""
    td = _find_obj(ser, 3) or {}
    keys = ("m_nCurWeather", "m_nCurWindLevel", "m_nCurDisaster",
            "m_CurEnvID", "m_nCurSeason", "m_nCurrentYearPercent")
    return {k: td.get(k) for k in keys if k in td}


def summarize(ser: Dict[str, Any]) -> Dict[str, Any]:
    """汇总只读摘要：时间、环境、资源、对象计数。"""
    objs = ser.get("tbObjInfos", [])
    counts: Dict[int, int] = {}
    for obj in objs:
        cid = obj.get("CID")
        counts[cid] = counts.get(cid, 0) + 1
    return {
        "time": extract_time(ser),
        "env": extract_env(ser),
        "resources": extract_resources(ser),
        "object_count": len(objs),
        "cid_counts": counts,
    }
