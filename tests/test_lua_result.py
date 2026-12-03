"""
woldvein Trainer v0.5.0 — lua_result 归一化与错误解析单测（离线，不依赖游戏进程）

运行：
    python -m pytest tests/test_lua_result.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.lua_result import parse_lua_result, is_error, error_message, RESULT_FAILURE


class TestParseLuaResult(unittest.TestCase):

    def test_number_positive(self):
        r = parse_lua_result(1, True)
        self.assertTrue(r["success"])
        self.assertEqual(r["kind"], "number")
        self.assertEqual(r["value"], 1)
        self.assertIsNone(r["error"])

    def test_number_zero_failure(self):
        r = parse_lua_result(0, False)
        self.assertFalse(r["success"])
        self.assertEqual(r["value"], 0)

    def test_bool(self):
        r = parse_lua_result(True)
        self.assertTrue(r["success"])
        self.assertEqual(r["value"], 1)

    def test_failure_sentinel(self):
        r = parse_lua_result(RESULT_FAILURE)
        self.assertFalse(r["success"])
        self.assertEqual(r["kind"], "failure")
        self.assertIsNotNone(r["error"])

    def test_none_result(self):
        r = parse_lua_result(None)
        self.assertFalse(r["success"])
        self.assertIsNotNone(r["error"])

    def test_plain_string(self):
        r = parse_lua_result("知名度 +1000")
        self.assertTrue(r["success"])
        self.assertEqual(r["kind"], "string")
        self.assertEqual(r["value"], "知名度 +1000")

    def test_json_object(self):
        r = parse_lua_result('{"money": 100, "mineral": 5}')
        self.assertTrue(r["success"])
        self.assertEqual(r["kind"], "object")
        self.assertEqual(r["value"]["money"], 100)

    def test_json_nested_object(self):
        r = parse_lua_result('{"camp": {"boom": 14, "tags": ["a", "b"]}}')
        self.assertEqual(r["value"]["camp"]["tags"], ["a", "b"])

    def test_json_array(self):
        r = parse_lua_result('[1, 2, 3]')
        self.assertTrue(r["success"])
        self.assertEqual(r["kind"], "array")
        self.assertEqual(r["value"], [1, 2, 3])

    def test_error_object(self):
        r = parse_lua_result('{"error": true, "message": "g_camp 不存在"}')
        self.assertFalse(r["success"])
        self.assertEqual(r["kind"], "error")
        self.assertEqual(r["error"], "g_camp 不存在")

    def test_error_object_dict_input(self):
        r = parse_lua_result({"error": True, "msg": "boom 模块缺失"})
        self.assertFalse(r["success"])
        self.assertEqual(r["error"], "boom 模块缺失")

    def test_error_prefix(self):
        r = parse_lua_result("[错误] g_LReputationMgr 未找到")
        self.assertFalse(r["success"])
        self.assertEqual(r["error"], "g_LReputationMgr 未找到")

    def test_failure_prefix(self):
        r = parse_lua_result("[失败] 资源写入被拒绝")
        self.assertFalse(r["success"])
        self.assertEqual(r["error"], "资源写入被拒绝")

    def test_invalid_json_falls_back_to_string(self):
        # 形似 JSON 但解析失败：不应抛异常，回退为普通字符串
        r = parse_lua_result('{"unclosed":')
        self.assertTrue(r["success"])
        self.assertEqual(r["kind"], "string")

    def test_is_error_and_message_helpers(self):
        self.assertTrue(is_error(RESULT_FAILURE))
        self.assertFalse(is_error("ok"))
        self.assertEqual(error_message("[错误] 栈溢出"), "栈溢出")
        self.assertIsNone(error_message("ok"))

    def test_already_parsed_dict_passthrough(self):
        r = parse_lua_result({"a": 1})
        self.assertTrue(r["success"])
        self.assertEqual(r["value"], {"a": 1})


if __name__ == "__main__":
    unittest.main()
