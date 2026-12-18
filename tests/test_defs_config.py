"""
woldvein Trainer - 定义源 / 常量 / 配置 离线单元测试

覆盖纯 Python、不依赖真实游戏或图形会话的一致性校验：
    - resource_defs：资源 ID / key 唯一，人口无热键
    - hotkey_defs：默认组合唯一，resource_id 与资源定义双向对齐
    - constants：版本/时间/钳制区间/更新仓库常量
    - config：默认配置键齐全，深合并补全缺键，未知键保留

运行：python -m pytest tests/test_defs_config.py -q
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestResourceDefs(unittest.TestCase):
    def setUp(self):
        from src.resource_defs import RESOURCES, get_by_id, get_id_to_field
        self.resources = RESOURCES
        self.get_by_id = get_by_id
        self.get_id_to_field = get_id_to_field

    def test_ids_unique(self):
        ids = [r["id"] for r in self.resources]
        self.assertEqual(len(ids), len(set(ids)))

    def test_keys_unique(self):
        keys = [r["key"] for r in self.resources]
        self.assertEqual(len(keys), len(set(keys)))

    def test_population_has_no_hotkey(self):
        pop = self.get_by_id(7)
        self.assertIsNotNone(pop)
        self.assertEqual(pop["key"], "population")
        self.assertIsNone(pop["hotkey_key"])

    def test_get_by_id_missing(self):
        self.assertIsNone(self.get_by_id(9999))

    def test_id_to_field_mapping(self):
        mapping = self.get_id_to_field()
        self.assertEqual(mapping[1], "money")
        self.assertEqual(mapping[25], "essence")
        self.assertEqual(len(mapping), len(self.resources))


class TestHotkeyDefs(unittest.TestCase):
    def setUp(self):
        from src.hotkey_defs import HOTKEY_DEFS, get_default_hotkeys, get_resource_hotkey
        self.defs = HOTKEY_DEFS
        self.defaults = get_default_hotkeys()
        self.get_resource_hotkey = get_resource_hotkey

    def test_default_combos_unique(self):
        combos = list(self.defaults.values())
        self.assertEqual(len(combos), len(set(combos)))

    def test_resource_id_back_matches_resource(self):
        from src.resource_defs import get_by_id
        for key, d in self.defs.items():
            if d["resource_id"] is not None:
                res = get_by_id(d["resource_id"])
                self.assertIsNotNone(res, f"热键 {key} 的 resource_id {d['resource_id']} 无对应资源")
                self.assertEqual(res["hotkey_key"], key)

    def test_resource_hotkey_roundtrip(self):
        for key, d in self.defs.items():
            if d["resource_id"] is not None:
                self.assertEqual(self.get_resource_hotkey(d["resource_id"]), d["default"])

    def test_non_resource_hotkeys_have_null_resource(self):
        for name in ("fame", "creative_mode", "happiness"):
            self.assertIsNone(self.defs[name]["resource_id"])

    def test_defaults_match_definitions(self):
        self.assertEqual(self.defaults["money"], "Ctrl+F1")
        self.assertEqual(self.defaults["mineral"], "Ctrl+F6")
        self.assertEqual(self.defaults["fame"], "Ctrl+F9")
        self.assertEqual(self.defaults["essence"], "Ctrl+F11")


class TestConstants(unittest.TestCase):
    def setUp(self):
        from src import constants
        self.c = constants

    def test_version_format(self):
        self.assertRegex(self.c.APP_VERSION, r"^\d+\.\d+\.\d+(\.\d+)?$")

    def test_trainer_repo_set(self):
        self.assertRegex(self.c.TRAINER_REPO, r"^[\w.-]+/[\w.-]+$")

    def test_tick_delta(self):
        self.assertAlmostEqual(self.c.TICK_DELTA_BASE,
                               float(self.c.DAY_TIME_REAL) / float(self.c.DAY_TICK_COUNT))

    def test_time_speed_bounds(self):
        self.assertLess(self.c.TIME_SPEED_MIN, self.c.TIME_SPEED_MAX)
        self.assertGreater(self.c.TIME_SPEED_MAX, 1.0)

    def test_calendar_constants(self):
        self.assertEqual(self.c.DAYS_PER_YEAR,
                         self.c.DAYS_PER_MONTH * self.c.MONTHS_PER_YEAR)


class TestConfigDefaults(unittest.TestCase):
    def setUp(self):
        from src.config import DEFAULT_CONFIG, _deep_merge
        self.defaults = DEFAULT_CONFIG
        self.deep_merge = _deep_merge

    def test_required_keys_present(self):
        for key in ("game_path", "game_exe", "steam_app_id", "dll_path", "hotkeys",
                    "creative_mode", "window", "auto_detect_game", "hotkeys_enabled",
                    "theme", "update_url"):
            self.assertIn(key, self.defaults, f"缺默认配置项 {key}")

    def test_update_url_default_empty(self):
        self.assertEqual(self.defaults["update_url"], "")

    def test_hotkeys_match_default_source(self):
        from src.hotkey_defs import get_default_hotkeys
        self.assertEqual(self.defaults["hotkeys"], get_default_hotkeys())

    def test_deep_merge_fills_missing_nested(self):
        merged = self.deep_merge(self.defaults, {"creative_mode": {"max_boom": False}})
        self.assertFalse(merged["creative_mode"]["max_boom"])
        self.assertTrue(merged["creative_mode"]["unlock_all_buildings"])

    def test_deep_merge_preserves_unknown_key(self):
        merged = self.deep_merge(self.defaults, {"custom_flag": "keep-me"})
        self.assertEqual(merged["custom_flag"], "keep-me")

    def test_deep_merge_does_not_mutate_base(self):
        base = {"a": {"x": 1}, "b": 2}
        self.deep_merge(base, {"a": {"y": 3}})
        self.assertNotIn("y", base["a"])
        self.assertEqual(base["b"], 2)


if __name__ == "__main__":
    unittest.main()
