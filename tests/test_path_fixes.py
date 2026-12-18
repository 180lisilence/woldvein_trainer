# -*- coding: utf-8 -*-
"""
0.5.4 真机实测后定位的确定性路径修复回归测试。

隔离 Lua 通道：把各模块的 execute_lua_safe 换成捕获 Lua 源码的假函数，
只断言生成的 Lua 走了正确的 g_camp 子表 / 管理器方法，不再回退到旧的
顶层错误字段。不连游戏、不注入。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)

from src import cheat_tools
from src import advanced_tools
from src import resource_editor


def _capture(module):
    """返回 (captured dict, 替换用的假 execute_lua_safe)。"""
    bag = {}

    def fake(code, **kwargs):
        bag["code"] = code
        return True, code

    module.execute_lua_safe = fake
    return bag


class TestCampSubtablePaths(unittest.TestCase):
    """boom / creativity / prosperity 必须走 g_camp.boom / g_camp.creativity 子表。"""

    def setUp(self):
        self.bag = _capture(cheat_tools)

    def test_boom_level_uses_boom_subtable(self):
        cheat_tools.set_boom_level(14)
        code = self.bag["code"]
        self.assertIn("g_camp.boom", code)
        self.assertNotIn("g_camp.boomLevel =", code)

    def test_prosperity_uses_boom_subtable(self):
        cheat_tools.set_prosperity(1000)
        code = self.bag["code"]
        self.assertIn("g_camp.boom", code)
        self.assertNotIn("g_camp.prosperity =", code)

    def test_creativity_uses_creativity_subtable(self):
        cheat_tools.set_creativity(200)
        code = self.bag["code"]
        self.assertIn("g_camp.creativity", code)
        # 旧写法会把整张子表覆盖成数字，必须禁止
        self.assertNotRegex(code, r"g_camp\.creativity\s*=\s*\d")

    def test_core_stats_reads_subtables(self):
        cheat_tools.get_core_stats()
        code = self.bag["code"]
        self.assertIn("boom.boomLevel", code)
        self.assertIn("boom.prosperity", code)
        self.assertIn("cre.creativity", code)
        self.assertNotIn("g_camp.boomLevel", code)
        self.assertNotIn("g_camp.prosperityLevel", code)
        self.assertNotIn("m_nActiveDisasters", code)


class TestDisasterPaths(unittest.TestCase):
    """活跃灾害走 GetAllActiveDisaster / GetActiveDisasterNum，不存在 m_nActiveDisasters。"""

    def setUp(self):
        self.bag = _capture(cheat_tools)

    def test_close_disasters_walk_active_list(self):
        cheat_tools.close_all_disasters()
        code = self.bag["code"]
        self.assertIn("GetAllActiveDisaster", code)
        self.assertIn("Close", code)
        self.assertIn("SetActive", code)
        self.assertNotIn("m_nActiveDisasters", code)

    def test_disaster_info_uses_active_num_getter(self):
        cheat_tools.get_disaster_info()
        code = self.bag["code"]
        self.assertIn("GetActiveDisasterNum", code)
        self.assertIn("IsActive", code)
        self.assertNotIn("m_nActiveDisasters", code)

    def test_disable_triggers_no_fake_counter_field(self):
        cheat_tools.disable_disaster_triggers()
        code = self.bag["code"]
        self.assertNotIn("m_nActiveDisasters", code)


class TestAchievementPath(unittest.TestCase):
    """成就逐条走 UnlockAchievement 推平台计数，GM 仅作本地状态兜底。"""

    def setUp(self):
        self.bag = _capture(cheat_tools)

    def test_unlock_uses_unlock_achievement(self):
        cheat_tools.unlock_all_achievements()
        code = self.bag["code"]
        self.assertIn("UnlockAchievement", code)
        self.assertIn("unlockAchNumber", code)


class TestCityGrowPath(unittest.TestCase):
    """城市成长先补建 playerInfo，避免 GetPlayerInfo 为 nil 报错。"""

    def setUp(self):
        self.bag = _capture(cheat_tools)

    def test_grow_rebuilds_player_info(self):
        cheat_tools.grow_all_cities()
        code = self.bag["code"]
        self.assertIn("UpdatePlayerInfo", code)
        self.assertIn("AllCitiesGrow", code)


class TestSeasonRestorePath(unittest.TestCase):
    """季节还原必须对齐 hook 保存的全局名、挂回实例并按月份重算。"""

    def setUp(self):
        self.bag = _capture(advanced_tools)

    def test_restore_aligns_hook_globals_and_recalc(self):
        advanced_tools.restore_season()
        code = self.bag["code"]
        self.assertIn("g_trainer_orig_GetCurSeason", code)
        self.assertIn("g_trainer_orig_GetSeason", code)
        self.assertIn("_updateSeason", code)
        # 旧的对不上的全局名不得出现
        self.assertNotIn("_G._orig_GetCurSeason", code)
        self.assertNotIn("_G._orig_GetSeason", code)


class TestResourceZeroIncludesEssence(unittest.TestCase):
    """资源归零必须覆盖精华 id25。"""

    def test_zero_list_contains_essence(self):
        self.assertIn("25", resource_editor.LUA_ZERO_RESOURCES)


class TestPopulationGetter(unittest.TestCase):
    """状态快照人口优先走 getter（含匠人/学者/流民/临时），兜底 id7。"""

    def test_snapshot_lua_uses_demilitarized_getter(self):
        path = os.path.join(_ROOT, "src", "lua_engine.py")
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn("GetDemilitarizedPopulation", src)


class TestResourceModifyPath(unittest.TestCase):
    """资源增减走原生 ModifySourceValue（同步 PostManager + UI 事件），不裸写表。"""

    def test_add_resource_uses_native_modify(self):
        self.assertIn("ModifySourceValue", resource_editor.LUA_ADD_RESOURCE if hasattr(resource_editor, "LUA_ADD_RESOURCE") else _read("lua_engine.py", "LUA_ADD_RESOURCE"))
        src = _read("lua_engine.py", "LUA_ADD_RESOURCE")
        self.assertIn("GetSourceValue", src)
        self.assertIn("->", src)

    def test_zero_resources_refresh_provider_event(self):
        self.assertIn("S2UI_OnUpdateBaseBlockSources", resource_editor.LUA_ZERO_RESOURCES)

    def test_max_happiness_emits_happiness_event(self):
        self.assertIn("S2UI_OnUpdateHappiness", resource_editor.LUA_MAX_HAPPINESS if hasattr(resource_editor, "LUA_MAX_HAPPINESS") else _read("lua_engine.py", "LUA_MAX_HAPPINESS"))

    def test_add_fame_unlocks_lock_and_refreshes(self):
        src = _read("lua_engine.py", "LUA_ADD_FAME")
        self.assertIn("reputationLock", src)
        self.assertIn("SetReputation", src)
        self.assertIn("OnUpdateReputation", src)


class TestCoreValuePath(unittest.TestCase):
    """金钱/创造/繁荣走原生子表方法并刷新面板，不再写错字段。"""

    def test_money_uses_source_one_not_record(self):
        self.bag = _capture(cheat_tools)
        cheat_tools.set_money(9999999)
        code = self.bag["code"]
        self.assertIn("ModifySourceValue(1", code)
        self.assertNotIn("m_nMoneyRecord", code)

    def test_prosperity_relevels_and_refreshes(self):
        self.bag = _capture(cheat_tools)
        cheat_tools.set_prosperity(999)
        code = self.bag["code"]
        self.assertIn("GetProsperityLevelByScore", code)
        self.assertIn("SetProsperityLevel", code)
        self.assertIn("OnUpdateBoom", code)

    def test_creativity_raises_limit_if_needed(self):
        self.bag = _capture(cheat_tools)
        cheat_tools.set_creativity(999)
        code = self.bag["code"]
        self.assertIn("SetCreativityLimit", code)

    def test_core_stats_money_from_source(self):
        self.bag = _capture(cheat_tools)
        cheat_tools.get_core_stats()
        code = self.bag["code"]
        self.assertNotIn("m_nMoneyRecord", code)
        self.assertIn("GetSourceValue(1)", code)


def _read(module, const_name):
    """读取 src/<module> 中指定模板常量源码片段。"""
    import re
    path = os.path.join(_ROOT, "src", module)
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    m = re.search(const_name + r" = r?\"\"\"(.*?)\"\"\"", src, re.S)
    return m.group(1) if m else ""


class TestNpcManagerPath(unittest.TestCase):
    """NPC 管理器解析走 GetNpcManager() 兜底，销毁遍历 m_tbAllNpcs。"""

    def test_resolver_falls_back_to_get_npc_manager(self):
        from src import npc_controller
        self.assertIn("GetNpcManager", npc_controller._LUA_NPC_CORE)

    def test_remove_all_uses_m_tbAllNpcs(self):
        self.assertIn("m_tbAllNpcs", advanced_tools.LUA_NPC_REMOVE_ALL)
        self.assertIn("RemoveNpc", advanced_tools.LUA_NPC_REMOVE_ALL)

    def test_full_population_prefers_population_manager(self):
        from src import world_tools
        self.assertIn("g_LPopulationManager", world_tools.LUA_BUILDING_FULL_POP)
        self.assertIn("GM_FullAllBuildingPopulation", world_tools.LUA_BUILDING_FULL_POP)


class TestTrainerLibPrefix(unittest.TestCase):
    """辅助库（__trainer_dump 等）必须随每次 Lua 执行前置注入。"""

    def test_execute_lua_prefixes_lib(self):
        path = os.path.join(_ROOT, "src", "lua_engine.py")
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn("LUA_TRAINER_LIB", src)
        self.assertIn("_LIB_PREFIX", src)
        # 辅助库本体必须定义 dump 函数
        from src import lua_lib
        self.assertIn("__trainer_dump", lua_lib.LUA_TRAINER_LIB)


class TestAdvisorPath(unittest.TestCase):
    """谋士满级走真实能力标量字段与满意度字段，训练维度为字段名而非数字。"""

    def test_max_all_uses_real_fields(self):
        t = advanced_tools.LUA_ADVISOR_MAX_ALL
        for field in ["Capacity", "Revenue", "Compete", "Energy"]:
            self.assertIn(field, t)
        self.assertIn("_nSatisficing", t)
        # 旧无效占位字段已移除
        self.assertNotIn("m_nLoyalty", t)
        self.assertNotIn("m_nAbility", t)
        self.assertNotIn('"loyalty"', t)
        self.assertNotIn('"ability"', t)

    def test_train_dimension_is_field_name(self):
        t = advanced_tools.LUA_ADVISOR_MAX_ALL
        # 训练维度必须是字段名表，不能再是数字 1..8
        self.assertIn('{"Capacity", "Revenue", "Compete", "Energy"}', t)
        self.assertNotIn("for d = 1, 8", t)

    def test_probe_uses_real_manager(self):
        p = advanced_tools.LUA_ADVISOR_PROBE
        self.assertIn("g_LOfficeManager", p)
        self.assertIn("GetAllIDLEAdvisers", p)


class TestWeatherPath(unittest.TestCase):
    """天气固定走 LockWeater + _UpdateWeather，枚举名映射齐全，旧接口保留。"""

    def test_set_weather_locks_type_and_switches(self):
        self.assertIn("LockWeater", cheat_tools._LUA_SET_WEATHER)
        self.assertIn("_UpdateWeather", cheat_tools._LUA_SET_WEATHER)
        self.assertIn("DEBUG_FIXED", cheat_tools._LUA_SET_WEATHER)
        self.assertEqual(
            set(cheat_tools._WEATHER_ENUM_NAME), {"sunny", "cloudy", "rain", "snow"})
        self.assertTrue(callable(cheat_tools.fix_weather))

    def test_set_weather_off_unlocks(self):
        enum = "{" + ", ".join(
            '%s="%s"' % (k, v) for k, v in cheat_tools._WEATHER_ENUM_NAME.items()) + "}"
        lua = cheat_tools._LUA_SET_WEATHER.replace("__KEY__", "off").replace("__ENUM_NAME__", enum)
        self.assertIn("DEBUG_FIXED = false", lua)
        self.assertIn("m_bLockWeater = nil", lua)


class TestUiReportPath(unittest.TestCase):
    """回显大弹窗方法存在，探查/诊断类按钮接入 report 包装。"""

    def _read_ui(self):
        with open(os.path.join(_ROOT, "trainer_ui_tk.py"), encoding="utf-8") as f:
            return f.read()

    def test_report_dialog_methods_present(self):
        src = self._read_ui()
        self.assertIn("_show_report_dialog", src)
        self.assertIn("_run_async_report", src)

    def test_probe_buttons_use_report(self):
        src = self._read_ui()
        self.assertIn("_run_async_report(advanced_tools.get_npc_list", src)
        self.assertIn("_run_async_report(advanced_tools.get_building_list", src)
        self.assertIn("_run_async_report(diagnose_unlock_status", src)
        self.assertIn("_run_async_report(cheat_tools.get_core_stats", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
