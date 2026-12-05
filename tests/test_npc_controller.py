"""
woldvein Trainer v0.5.1 — npc_controller 离线单测（伪造执行器，不连游戏）。

运行：
    python -m pytest tests/test_npc_controller.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import npc_controller


class FakeExecutor:
    """捕获投递的 Lua 代码，返回固定 (success, result)。"""

    def __init__(self, result=(True, "[成功] 测试返回")):
        self.calls = []
        self.result = result

    def __call__(self, code, timeout=None):
        self.calls.append(code)
        return self.result


def _patch_executor(testcase, result=(True, "[成功] 测试返回")):
    fake = FakeExecutor(result)
    testcase._original = npc_controller.execute_lua_safe
    npc_controller.execute_lua_safe = fake
    testcase.addCleanup(setattr, npc_controller, "execute_lua_safe", testcase._original)
    return fake


class TestNpcControllerValidation(unittest.TestCase):

    def test_empty_id_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.inspect_npc("")
        self.assertFalse(ok)
        self.assertIn("ID", msg)
        self.assertEqual(len(fake.calls), 0)

    def test_none_id_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.teleport_npc(None, 1, 2, 3)
        self.assertFalse(ok)
        self.assertEqual(len(fake.calls), 0)

    def test_bad_coord_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.teleport_npc("12", "abc", 2, 3)
        self.assertFalse(ok)
        self.assertIn("坐标", msg)
        self.assertEqual(len(fake.calls), 0)

    def test_coord_out_of_range_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.move_npc("12", 999999999, 2, 3)
        self.assertFalse(ok)
        self.assertEqual(len(fake.calls), 0)

    def test_bad_rotation_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.rotate_npc("12", "x", 0, 0)
        self.assertFalse(ok)
        self.assertEqual(len(fake.calls), 0)


class TestParseNpcList(unittest.TestCase):

    def test_parse_id_name_career(self):
        text = (
            "NPC总数: 2 (显示前50个)  来源=CityNpcMgr\n"
            "  id=1, name=张三, age=30, gender=男, career=木匠, pos=10.0,20.0,30.0\n"
            "  id=2, name=李四, career=商人, working=1\n"
        )
        items = npc_controller.parse_npc_list(text)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["id"], "1")
        self.assertEqual(items[0]["name"], "张三")
        self.assertEqual(items[0]["career"], "木匠")
        self.assertEqual(items[0]["label"], "#1  张三（木匠）")
        self.assertEqual(items[1]["id"], "2")
        self.assertEqual(items[1]["label"], "#2  李四（商人）")

    def test_parse_missing_name_fallback(self):
        items = npc_controller.parse_npc_list("  id=7, age=22\n")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "<未命名>")
        self.assertEqual(items[0]["label"], "#7  <未命名>")

    def test_parse_empty_and_header_skipped(self):
        self.assertEqual(npc_controller.parse_npc_list(""), [])
        self.assertEqual(npc_controller.parse_npc_list(None), [])
        items = npc_controller.parse_npc_list("NPC总数: 0  来源=CityNpcMgr\n  无实体\n")
        self.assertEqual(items, [])


class TestNpcControllerTemplates(unittest.TestCase):

    def test_list_script_resolves_m_tbAllNpcs(self):
        fake = _patch_executor(self)
        npc_controller.list_npcs()
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("m_tbAllNpcs", fake.calls[0])
        self.assertIn("__resolve_npc", fake.calls[0])

    def test_inspect_substitutes_id(self):
        fake = _patch_executor(self)
        npc_controller.inspect_npc("42")
        self.assertIn('__find_npc(mgr, tbl, "42")', fake.calls[0])
        self.assertIn("可用方法", fake.calls[0])

    def test_teleport_substitutes_coords(self):
        fake = _patch_executor(self)
        npc_controller.teleport_npc("7", 10.5, 20, -3.25)
        code = fake.calls[0]
        self.assertIn('__find_npc(mgr, tbl, "7")', code)
        self.assertIn("SetWorldPosition(10.5, 20.0, -3.25)", code)
        self.assertNotIn("__SID__", code)
        self.assertNotIn("__X__", code)

    def test_move_substitutes_coords(self):
        fake = _patch_executor(self)
        npc_controller.move_npc("8", 1, 2, 3)
        self.assertIn("npc:Move(1.0, 2.0, 3.0)", fake.calls[0])

    def test_rotate_substitutes_angles(self):
        fake = _patch_executor(self)
        npc_controller.rotate_npc("9", 10, 90, 0)
        self.assertIn("SetWorldRotation(10.0, 90.0, 0.0)", fake.calls[0])

    def test_visible_true_false(self):
        fake = _patch_executor(self)
        npc_controller.set_npc_visible("10", True)
        self.assertIn("SetVisible(true)", fake.calls[0])
        npc_controller.set_npc_visible("10", False)
        self.assertIn("SetVisible(false)", fake.calls[1])

    def test_career_string_escaped(self):
        fake = _patch_executor(self)
        npc_controller.set_npc_career("11", '木匠"学徒\\x')
        code = fake.calls[0]
        self.assertIn('npc.Career = "木匠\\"学徒\\\\x"', code)

    def test_release_building_rendered(self):
        fake = _patch_executor(self)
        npc_controller.release_npc_building("12")
        self.assertIn("ReleaseOccupiedBuilding", fake.calls[0])

    def test_say_empty_text_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.say_npc_chat("15", "   ")
        self.assertFalse(ok)
        self.assertIn("不能为空", msg)
        self.assertEqual(len(fake.calls), 0)

    def test_say_over_length_rejected(self):
        fake = _patch_executor(self)
        ok, msg = npc_controller.say_npc_chat("15", "字" * 121)
        self.assertFalse(ok)
        self.assertIn("不能超过", msg)
        self.assertEqual(len(fake.calls), 0)

    def test_say_text_escaped_and_rendered(self):
        fake = _patch_executor(self)
        npc_controller.say_npc_chat("15", '你好"世界\\x')
        code = fake.calls[0]
        self.assertIn('chatMgr:AddChat(npc, "你好\\"世界\\\\x")', code)
        self.assertIn("GetChatManager", code)
        self.assertIn("g_ChatNameplateManager", code)

    def test_destroy_rendered(self):
        fake = _patch_executor(self)
        npc_controller.destroy_npc("13")
        self.assertIn("mgr:DestroyNpc(npc)", fake.calls[0])

    def test_focus_camera_rendered(self):
        fake = _patch_executor(self)
        npc_controller.focus_camera_on_npc("14")
        self.assertIn("g_CameraController:SetPosition", fake.calls[0])

    def test_all_templates_have_no_leftover_placeholders(self):
        """渲染后不得残留未填充的 %()s 占位符。"""
        fake = _patch_executor(self)
        npc_controller.list_npcs()
        npc_controller.inspect_npc("1")
        npc_controller.teleport_npc("1", 1, 2, 3)
        npc_controller.move_npc("1", 1, 2, 3)
        npc_controller.rotate_npc("1", 1, 2, 3)
        npc_controller.set_npc_visible("1", True)
        npc_controller.set_npc_career("1", "x")
        npc_controller.release_npc_building("1")
        npc_controller.destroy_npc("1")
        npc_controller.focus_camera_on_npc("1")
        npc_controller.say_npc_chat("1", "测试喊话")
        for code in fake.calls:
            self.assertNotIn("__SID__", code)
            self.assertNotIn("__CAREER__", code)
            self.assertNotIn("__TEXT__", code)


if __name__ == "__main__":
    unittest.main()
