"""
woldvein Trainer - 自测反馈清单模块

把网页版《功能自测清单》融合进修改器：在程序内逐条点选状态、填写反馈，
结果即时落盘到本地结果文件，**以最后一次点击为准**（覆盖同一条目的旧记录）。

落盘位置（runtime_config_dir，打包后即 EXE 所在目录，不写 C 盘）：
    self_test/功能自测结果.json   结构化结果（与 ziceresult 旧格式对齐）
    self_test/self_test_click.log  每次点击的追加流水记录

状态枚举与网页版一致：未测 / 起效 / 无效 / 报错 / 存疑（无效与报错拆开）。
本模块不依赖 UI，可离线单测。
"""
import csv
import io
import json
import os
import datetime

from .atomic_file import atomic_write_json, atomic_write_text
from .constants import runtime_config_dir, APP_VERSION

# ---------------------------------------------------------------- 状态枚举
# (key, 展示文案)
STATUS = [
    ("untested", "⬜ 未测"),
    ("ok", "✅ 起效"),
    ("bad", "❌ 无效"),
    ("error", "🐞 报错"),
    ("doubt", "⚠️ 存疑"),
]
STATUS_KEYS = [k for k, _ in STATUS]
STATUS_LABEL = dict(STATUS)

# 哪些状态需要在右侧展开反馈框
FB_STATUS = {"bad", "error", "doubt"}
FB_PLACEHOLDER = {
    "bad": "无效现象：点了没反应、数值没变、面板没刷新、没生效…",
    "error": "报错信息：弹窗文本 / Lua 错误 / 崩溃现象 / 报错出处…",
    "doubt": "存疑点：本次偶发或与上次表现不一致、触发条件不清、显示不全、体验问题…",
}

# ---------------------------------------------------------------- 清单数据
# 结构：NAV -> {name, icon, groups:[{title, items:[[name, fn, type], ...]}]}
#   type: action=游戏内功能；system=系统/文件；ui=界面
# 与网页版《功能自测清单.html》NAV 严格一一对应。
CHECKLIST = [
    {
        "name": "主页", "icon": "🏠",
        "groups": [
            {"title": "快速操作", "items": [
                ["启动游戏", "launch_game", "system"],
                ["注入 DLL", "inject", "system"],
                ["检测游戏进程", "detect", "system"],
                ["一键系统诊断", "diagnostic", "system"],
                ["导出诊断报告", "diagnostic_export", "system"],
            ]},
            {"title": "资源修改", "items": [
                ["一键全部资源 +100万", "add_all_resources", "action"],
                ["资源归零", "zero_all_resources", "action"],
                ["幸福度最大", "max_happiness", "action"],
                ["知名度 +10000", "add_fame", "action"],
                ["恢复幸福度", "restore_happiness", "action"],
                ["+增加 · 金钱", "add_resource(1)", "action"],
                ["+增加 · 矿产", "add_resource(2)", "action"],
                ["+增加 · 木料", "add_resource(3)", "action"],
                ["+增加 · 衣物", "add_resource(4)", "action"],
                ["+增加 · 食物", "add_resource(5)", "action"],
                ["+增加 · 水", "add_resource(6)", "action"],
                ["+增加 · 人口", "add_resource(7)", "action"],
                ["+增加 · 盐", "add_resource(19)", "action"],
                ["+增加 · 酒", "add_resource(20)", "action"],
                ["+增加 · 精华", "add_resource(25)", "action"],
            ]},
        ],
    },
    {
        "name": "创造", "icon": "✨",
        "groups": [
            {"title": "创造选项", "items": [
                ["☑ 鸿业满级", "create_flag", "action"],
                ["☑ 全建筑解锁", "create_flag", "action"],
                ["☑ 无限资源", "create_flag", "action"],
                ["☑ 无限制升级", "create_flag", "action"],
                ["☑ 道路豁免", "create_flag", "action"],
                ["☑ 人口通用", "create_flag", "action"],
                ["☑ GM 模式", "create_flag", "action"],
                ["☑ 建筑免灾", "create_flag", "action"],
                ["☑ 无灾害", "create_flag", "action"],
            ]},
            {"title": "创造模式", "items": [
                ["全选", "", "ui"],
                ["反选", "", "ui"],
                ["开启创造模式", "enable_create", "action"],
                ["关闭创造模式", "disable_create", "action"],
                ["诊断解锁状态", "diagnose_create", "action"],
            ]},
        ],
    },
    {
        "name": "工具", "icon": "🔧",
        "groups": [
            {"title": "时间控制", "items": [
                ["1x/2x/4x/8x 加速", "set_time_speed", "action"],
                ["恢复速度", "restore_time_speed", "action"],
                ["春/夏/秋/冬", "set_season", "action"],
                ["恢复季节", "restore_season", "action"],
                ["跳过 1 天", "skip_days", "action"],
                ["跳过 10 天", "skip_days(10)", "action"],
                ["跳过 1 月", "skip_months", "action"],
                ["诊断时间", "diagnose_time_system", "action"],
            ]},
            {"title": "天气控制", "items": [
                ["固定晴天", "fix_weather", "action"],
                ["固定雨天", "set_weather(rain)", "action"],
                ["固定阴天", "set_weather(cloudy)", "action"],
                ["固定小雪", "set_weather(snow)", "action"],
                ["恢复天气", "restore_weather", "action"],
                ["天气诊断", "get_weather_info", "action"],
            ]},
            {"title": "NPC / 人口", "items": [
                ["探查 NPC", "get_npc_list", "action"],
                ["谋士升满级", "max_all_advisors", "action"],
                ["探查谋士", "probe_advisors", "action"],
                ["人口满员", "full_population_all", "action"],
                ["NPC 详情", "probe_npc_detail", "action"],
                ["传送 NPC", "npc:teleport", "action"],
                ["走向 NPC", "npc:walk", "action"],
                ["朝向 NPC", "npc:rotate", "action"],
                ["隐藏 NPC", "npc:hide", "action"],
                ["显示 NPC", "npc:show", "action"],
                ["改职业", "npc:job", "action"],
                ["释放岗位", "npc:release", "action"],
                ["NPC 喊话", "npc:shout", "action"],
                ["相机定位", "npc:camera", "action"],
                ["销毁 NPC", "remove_all_npcs", "action"],
            ]},
            {"title": "建造控制", "items": [
                ["建筑列表", "get_building_list", "action"],
                ["全部升级", "upgrade_all_buildings", "action"],
                ["全部完工", "finish_all_buildings", "action"],
                ["升级到顶级", "upgrade_all_to_top", "action"],
            ]},
            {"title": "城市品阶", "items": [
                ["品阶 +1", "boom_upgrade_step", "action"],
                ["品阶满级", "boom_upgrade_to_max", "action"],
                ["完成条件", "complete_city_rank_conditions", "action"],
                ["品阶诊断", "diagnose_boom", "action"],
                ["城市全发展", "grow_all_cities", "action"],
            ]},
            {"title": "成就 / 地块 / 天赋", "items": [
                ["解锁全部成就", "unlock_all_achievements", "action"],
                ["解锁地块挑战", "unlock_block_challenge_achievements", "action"],
                ["探查成就", "probe_steam_achievements", "action"],
                ["解锁全部地块", "unlock_all_plots", "action"],
                ["探查地块", "probe_plots", "action"],
                ["解锁全部天赋", "unlock_all_talents", "action"],
                ["天赋全满级", "max_all_talents", "action"],
                ["+200 天赋点", "add_talent_points_200", "action"],
                ["天赋诊断", "diagnose_talent", "action"],
            ]},
            {"title": "灾害控制", "items": [
                ["清除地震", "clear_all_earthquakes", "action"],
                ["关闭全部灾害", "close_all_disasters", "action"],
                ["禁用灾害触发", "disable_disaster_triggers", "action"],
                ["清除自然灾害", "clear_natural_disaster", "action"],
                ["清除人为灾害", "clear_manmade_disaster", "action"],
            ]},
            {"title": "节日控制", "items": [
                ["暂停节日", "pause_festival", "action"],
                ["关闭烟花", "close_fireworks", "action"],
                ["清除节日广告", "clear_all_festival_ads", "action"],
                ["固定季节(节日)", "fix_season", "action"],
                ["跳过时间事件", "skip_time_events", "action"],
            ]},
            {"title": "核心数值", "items": [
                ["设置金钱 999万", "set_money", "action"],
                ["设置幸福度 999", "set_happiness", "action"],
                ["设置创造力 999", "set_creativity", "action"],
                ["设置繁荣 999", "set_prosperity", "action"],
                ["设置品阶 14", "set_boom_level", "action"],
                ["核心状态", "get_core_stats", "action"],
            ]},
            {"title": "市场 / 经济 / 税收", "items": [
                ["市场价格 x0.1", "market_price_scale", "action"],
                ["恢复市场", "market_price_restore", "action"],
                ["解锁产业链", "unlock_industry_chain", "action"],
                ["清除难民", "clear_refugee", "action"],
                ["声望 +10000", "add_reputation", "action"],
                ["自动税收", "enable_auto_tax", "action"],
                ["免税", "enable_tax_exempt", "action"],
                ["恢复税收", "disable_tax_exempt", "action"],
                ["税收探查", "probe_tax", "action"],
            ]},
            {"title": "一键全开", "items": [
                ["🔥 开启全部作弊", "enable_all_cheats", "action"],
            ]},
        ],
    },
    {
        "name": "优化", "icon": "⚡",
        "groups": [
            {"title": "优化档位", "items": [
                ["保守 / 均衡 / 极致 档位", "optimize_profile", "system"],
            ]},
            {"title": "系统侧优化", "items": [
                ["锁定高性能独显", "gpu_lock", "system"],
                ["关闭全屏优化", "disable_fullscreen_opt", "system"],
            ]},
            {"title": "还原 / 刷新", "items": [
                ["一键还原到备份", "restore_backup", "system"],
                ["刷新状态", "refresh_status", "system"],
            ]},
        ],
    },
    {
        "name": "存档", "icon": "💾",
        "groups": [
            {"title": "存档列表", "items": [
                ["刷新存档列表", "save_refresh", "system"],
                ["备份当前存档", "save_backup", "system"],
                ["清理旧备份", "save_cleanup", "system"],
                ["打开文件夹", "save_open_dir", "system"],
                ["浏览...（选目录）", "save_browse", "system"],
                ["存档行 · 备份", "save_row_backup", "system"],
            ]},
            {"title": "解析存档", "items": [
                ["解析存档", "save_parse", "system"],
                ["刷新(解析页)", "save_parse_refresh", "system"],
            ]},
        ],
    },
    {
        "name": "监控", "icon": "📊",
        "groups": [
            {"title": "进程监控", "items": [
                ["一键系统诊断", "diagnostic", "system"],
                ["导出诊断报告", "diagnostic_export", "system"],
            ]},
        ],
    },
    {
        "name": "内部", "icon": "📦",
        "groups": [
            {"title": "调试面板", "items": [
                ["满天赋", "max_all_talents", "action"],
                ["资源归零", "zero_all_resources", "action"],
                ["一键全部资源 +100万", "add_all_resources", "action"],
                ["幸福度最大", "max_happiness", "action"],
                ["知名度 +1万", "add_fame", "action"],
                ["恢复幸福度", "restore_happiness", "action"],
                ["资源行 · +100万 / 增加", "add_resource", "action"],
            ]},
        ],
    },
    {
        "name": "离线", "icon": "🔓",
        "groups": [
            {"title": "安装 / 卸载", "items": [
                ["一键安装离线补丁", "offline_install", "system"],
                ["卸载还原", "offline_uninstall", "system"],
                ["运行自检", "offline_selftest", "system"],
            ]},
            {"title": "状态 / 启动", "items": [
                ["刷新(补丁)", "offline_refresh", "system"],
                ["启动游戏（离线）", "offline_launch", "system"],
                ["结束游戏进程", "offline_kill", "system"],
            ]},
        ],
    },
    {
        "name": "设置", "icon": "⚙️",
        "groups": [
            {"title": "窗口 / 文件", "items": [
                ["窗口大小 4 档", "window_size", "ui"],
                ["打开备份文件夹", "open_backup_dir", "system"],
                ["打开配置文件夹", "open_config_dir", "system"],
            ]},
            {"title": "语言 / 主题", "items": [
                ["界面语言下拉", "lang", "ui"],
                ["界面主题下拉", "theme", "ui"],
                ["🛑 紧急停止", "emergency_stop", "system"],
            ]},
            {"title": "预设方案", "items": [
                ["保存当前配置", "preset_save", "system"],
                ["加载预设", "preset_load", "system"],
                ["删除预设", "preset_delete", "system"],
                ["列出预设", "preset_list", "system"],
            ]},
            {"title": "热键设置", "items": [
                ["恢复默认热键", "hotkey_reset", "system"],
                ["重新注册热键", "hotkey_register", "system"],
                ["检测冲突", "hotkey_conflict", "system"],
            ]},
            {"title": "日志管理", "items": [
                ["清空日志文件", "log_clear", "system"],
                ["打开日志目录", "log_open_dir", "system"],
                ["复制日志路径", "log_copy_path", "system"],
            ]},
            {"title": "MOD 管理", "items": [
                ["检测 MOD 状态", "mod_check", "system"],
                ["安装散文件 MOD", "mod_install", "system"],
                ["卸载散文件 MOD", "mod_uninstall", "system"],
            ]},
            {"title": "弹窗", "items": [
                ["NPC 选择弹窗 · 确定 / 取消", "dialog", "ui"],
            ]},
        ],
    },
]


# ---------------------------------------------------------------- 路径
def result_dir():
    """自测结果目录（打包后即 EXE 所在目录下的 self_test）。"""
    return os.path.join(runtime_config_dir(), "self_test")


def json_path():
    return os.path.join(result_dir(), "功能自测结果.json")


def click_log_path():
    return os.path.join(result_dir(), "self_test_click.log")


# ---------------------------------------------------------------- 条目索引
def _all_items():
    """展开全部条目，返回 list[dict]，顺序与 CHECKLIST 一致。"""
    out = []
    for ni, nav in enumerate(CHECKLIST):
        for gi, group in enumerate(nav["groups"]):
            for ii, item in enumerate(group["items"]):
                name, fn, itype = item[0], item[1], item[2]
                out.append({
                    "id": item_id(ni, gi, ii),
                    "nav": nav["name"],
                    "group": group["title"],
                    "name": name,
                    "fn": fn,
                    "type": itype,
                })
    return out


def item_id(ni, gi, ii):
    """全局唯一 id：n{nav}_{group}_{item}，与网页版一致。"""
    return f"n{ni}_{gi}_{ii}"


def all_items():
    return _all_items()


def total_count():
    return len(_all_items())


# ---------------------------------------------------------------- 结果读写
def _normalize_status(status):
    if status in STATUS_KEYS:
        return status
    return "untested"


def load_results():
    """读取结果字典：id -> {status, feedback}。

    兼容两种落盘格式：
        1) 本模块结构化格式：{app, version, items:[{id,status,feedback,...}]}
        2) 网页 localStorage 扁平格式：{id: {status, feedback}}
    文件缺失/损坏时返回空字典，不抛异常。
    """
    path = json_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}

    results = {}
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        for it in data["items"]:
            if isinstance(it, dict) and it.get("id"):
                results[it["id"]] = {
                    "status": _normalize_status(it.get("status")),
                    "feedback": it.get("feedback") or "",
                }
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, dict):
                results[k] = {
                    "status": _normalize_status(v.get("status")),
                    "feedback": v.get("feedback") or "",
                }
    return results


def _dump(results):
    """把结果字典原子写回结构化 JSON 文件。"""
    items = []
    for meta in _all_items():
        r = results.get(meta["id"], {})
        items.append({
            "id": meta["id"],
            "nav": meta["nav"],
            "group": meta["group"],
            "name": meta["name"],
            "fn": meta["fn"],
            "type": meta["type"],
            "status": _normalize_status(r.get("status")),
            "feedback": r.get("feedback") or "",
        })
    payload = {
        "app": "woldvein_trainer",
        "version": APP_VERSION,
        "exported": datetime.datetime.now().isoformat(),
        "items": items,
    }
    atomic_write_json(json_path(), payload)
    return payload


def record(item_id, status, feedback=""):
    """记录一条反馈：覆盖同条目旧记录（最后点击为准），并追加点击流水。

    参数:
        item_id: _all_items() 中的 id
        status:  STATUS_KEYS 之一；非法值回退 untested
        feedback: 反馈文本（bad/error/doubt 建议填写）
    返回:
        (ok: bool, results: dict)
    """
    results = load_results()
    results[item_id] = {
        "status": _normalize_status(status),
        "feedback": feedback or "",
    }
    _dump(results)
    _append_click_log(item_id, results[item_id]["status"], feedback or "")
    return True, results


def update_feedback(item_id, feedback):
    """仅更新反馈文本，状态保持不变（输入框 oninput 调用）。"""
    results = load_results()
    if item_id not in results:
        results[item_id] = {"status": "untested", "feedback": feedback or ""}
    else:
        results[item_id]["feedback"] = feedback or ""
    _dump(results)
    return results


def batch_mark(status):
    """批量把全部条目标记为同一状态。返回 (count, results)。"""
    status = _normalize_status(status)
    results = {m["id"]: {"status": status, "feedback": ""} for m in _all_items()}
    _dump(results)
    _append_click_log("*", status, f"批量标记 {total_count()} 项")
    return total_count(), results


def clear_all():
    """清空全部进度与反馈。"""
    _dump({})
    _append_click_log("*", "untested", "清空全部进度")
    return True


def stats(results=None):
    """统计各状态计数。返回 dict：untested/ok/bad/error/doubt + total/tested。"""
    if results is None:
        results = load_results()
    c = {k: 0 for k in STATUS_KEYS}
    for meta in _all_items():
        r = results.get(meta["id"])
        c[r["status"] if r else "untested"] += 1
    total = total_count()
    c["total"] = total
    c["tested"] = total - c["untested"]
    return c


# ---------------------------------------------------------------- 导入导出
def export_json(path=None):
    """导出结构化 JSON。返回写出的路径。"""
    payload = _dump(load_results())
    if path:
        atomic_write_json(path, payload)
        return path
    return json_path()


def export_csv(path=None):
    """导出 CSV（带 BOM，Excel 直接打开不乱码）。返回写出的路径。"""
    if path is None:
        path = os.path.join(result_dir(), "功能自测结果.csv")
    results = load_results()
    head = ["导航", "分组", "功能", "后端函数", "类型", "状态", "反馈"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(head)
    for meta in _all_items():
        r = results.get(meta["id"], {})
        writer.writerow([
            meta["nav"], meta["group"], meta["name"], meta["fn"], meta["type"],
            STATUS_LABEL[_normalize_status(r.get("status"))], r.get("feedback") or "",
        ])
    atomic_write_text(path, "﻿" + buf.getvalue(), encoding="utf-8")
    return path

def import_json(path):
    """从 JSON 文件回填结果。返回 (回填条数, 错误信息 None=成功)。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return 0, str(e)

    incoming = {}
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        for it in data["items"]:
            if isinstance(it, dict) and it.get("id"):
                incoming[it["id"]] = {
                    "status": _normalize_status(it.get("status")),
                    "feedback": it.get("feedback") or "",
                }
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, dict):
                incoming[k] = {
                    "status": _normalize_status(v.get("status")),
                    "feedback": v.get("feedback") or "",
                }

    if not incoming:
        return 0, "文件中没有可导入的条目"

    results = load_results()
    results.update(incoming)
    _dump(results)
    _append_click_log("*", "untested", f"导入 {len(incoming)} 项")
    return len(incoming), None


# ---------------------------------------------------------------- 点击流水
def _append_click_log(item_id, status, feedback):
    """追加一行点击记录到 self_test_click.log（追加不覆盖）。"""
    try:
        os.makedirs(result_dir(), exist_ok=True)
        line = "[{ts}] {id} | {status} | {fb}\n".format(
            ts=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            id=item_id, status=status,
            fb=(feedback or "").replace("\n", " / "),
        )
        with open(click_log_path(), "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        # 流水记录失败不阻断主流程
        pass
