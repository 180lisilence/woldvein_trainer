"""AI 代理接入模块离线单测（不连注入器、不联网）。"""
import io
import os
import sys
import json
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ai.observation import Observation, FIELD_LABELS
from src.ai.action_schema import validate_action, ACTIONS
from src.ai.llm_client import OllamaClient, LLMError, parse_json_content
from src.ai.agent_loop import GameAgent, Decision


# ---------- 观测结构 ----------

class TestObservation(unittest.TestCase):

    def test_from_status_separates_known_and_missing(self):
        status = {"money": 1200, "food": 320, "population": 18, "happiness": None}
        obs = Observation.from_status(status, success=True)
        self.assertEqual(obs.get("money"), 1200)
        self.assertEqual(obs.get("food"), 320)
        self.assertIn("mineral", obs.missing)
        self.assertIn("happiness", obs.missing)  # None 视为缺失
        self.assertTrue(obs.trustworthy)

    def test_failure_marks_untrustworthy(self):
        obs = Observation.from_status({"money": 1}, success=False)
        self.assertFalse(obs.trustworthy)
        payload = obs.to_payload()
        self.assertFalse(payload["_trustworthy"])

    def test_payload_marks_missing_none(self):
        obs = Observation.from_status({"money": 1}, success=True)
        payload = obs.to_payload(mark_missing=True)
        self.assertIsNone(payload["mineral"])
        self.assertIn("mineral", payload["_missing"])

    def test_offline_empty_untrustworthy(self):
        obs = Observation.offline_empty()
        self.assertFalse(obs.trustworthy)
        self.assertEqual(set(obs.missing), set(FIELD_LABELS.keys()))

    def test_prompt_lines_list_every_field(self):
        obs = Observation.from_status({"money": 1200}, success=True)
        lines = obs.to_prompt_lines()
        self.assertEqual(len(lines), len(FIELD_LABELS))  # 可信时无额外说明行
        self.assertTrue(any("资金" in x and "1200" in x for x in lines))

    def test_prompt_lines_untrustworthy_extra_note(self):
        obs = Observation.from_status({"money": 1200}, success=False)
        lines = obs.to_prompt_lines()
        self.assertEqual(len(lines), len(FIELD_LABELS) + 1)
        self.assertTrue(any("不可信" in x for x in lines))


# ---------- 动作校验 ----------

class TestActionSchema(unittest.TestCase):

    def test_valid_add_resource(self):
        obj = {"thought": "缺粮", "action": "add_resource",
               "params": {"resource": "food", "amount": 200}}
        decision, issues = validate_action(obj)
        self.assertIsNotNone(decision)
        self.assertEqual(decision["action"], "add_resource")
        self.assertEqual(decision["params"], {"resource": "food", "amount": 200})
        self.assertEqual(issues, [])

    def test_valid_wait(self):
        decision, issues = validate_action({"action": "wait", "params": {}})
        self.assertIsNotNone(decision)
        self.assertEqual(decision["params"], {})

    def test_unknown_action_rejected(self):
        decision, issues = validate_action({"action": "hack_server", "params": {}})
        self.assertIsNone(decision)
        self.assertTrue(any("不在白名单" in x for x in issues))

    def test_required_param_missing_rejected(self):
        decision, issues = validate_action(
            {"action": "add_resource", "params": {"resource": "food"}})
        self.assertIsNone(decision)
        self.assertTrue(any("amount" in x and "缺失" in x for x in issues))

    def test_enum_out_of_range_rejected(self):
        decision, issues = validate_action(
            {"action": "add_resource", "params": {"resource": "gold", "amount": 10}})
        self.assertIsNone(decision)
        self.assertTrue(any("枚举" in x for x in issues))

    def test_int_bounds_rejected(self):
        decision, issues = validate_action(
            {"action": "add_resource", "params": {"resource": "food", "amount": -5}})
        self.assertIsNone(decision)
        self.assertTrue(any("下限" in x for x in issues))

    def test_non_int_rejected(self):
        decision, issues = validate_action(
            {"action": "add_resource", "params": {"resource": "food", "amount": "abc"}})
        self.assertIsNone(decision)
        self.assertTrue(any("整数" in x for x in issues))

    def test_unknown_param_dropped_with_warning(self):
        decision, issues = validate_action(
            {"action": "wait", "params": {"unknown_x": 1}})
        self.assertIsNotNone(decision)
        self.assertEqual(decision["params"], {})
        self.assertTrue(any("未知参数" in x for x in issues))

    def test_all_registered_actions_have_schema(self):
        for name, spec in ACTIONS.items():
            self.assertIn("label", spec)
            self.assertIn("params", spec)


# ---------- JSON 解析 ----------

class TestParseJson(unittest.TestCase):

    def test_plain_json(self):
        obj = parse_json_content('{"thought": "x", "action": "wait", "params": {}}')
        self.assertEqual(obj["action"], "wait")

    def test_fenced_json(self):
        text = '```json\n{"action": "wait", "params": {}}\n```'
        obj = parse_json_content(text)
        self.assertEqual(obj["action"], "wait")

    def test_noise_around_json(self):
        text = '好的，建议如下：{"action": "wait", "params": {}} 以上。'
        obj = parse_json_content(text)
        self.assertEqual(obj["action"], "wait")

    def test_empty_raises(self):
        with self.assertRaises(LLMError):
            parse_json_content("")

    def test_no_json_raises(self):
        with self.assertRaises(LLMError):
            parse_json_content("没有对象")


# ---------- LLM 客户端 ----------

class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestOllamaClient(unittest.TestCase):

    def _client(self, **kw):
        return OllamaClient(endpoint="http://127.0.0.1:11434/v1/chat/completions",
                            model="qwen3-4b-local:latest", **kw)

    def test_chat_extracts_content_and_meta(self):
        client = self._client()
        payload = {"choices": [{"message": {"content": '{"action":"wait"}'}}],
                   "model": "qwen3-4b-local:latest", "usage": {"total_tokens": 12}}
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(payload)):
            content, meta = client.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(content, '{"action":"wait"}')
        self.assertEqual(meta["usage"]["total_tokens"], 12)
        self.assertGreaterEqual(meta["duration_ms"], 0)

    def test_http_4xx_no_retry_raises(self):
        client = self._client(max_retries=2)
        err = urllib.error.HTTPError(
            client.endpoint, 400, "Bad Request", {},
            io.BytesIO(b'{"message": "bad request"}'))
        with mock.patch("urllib.request.urlopen", side_effect=err) as m:
            with self.assertRaises(LLMError) as ctx:
                client.chat([])
        self.assertIn("400", str(ctx.exception))
        self.assertEqual(m.call_count, 1)  # 4xx 不重试

    def test_connection_retries_then_raises(self):
        client = self._client(max_retries=1)
        with mock.patch("urllib.request.urlopen",
                        side_effect=urllib.error.URLError("refused")) as m:
            with self.assertRaises(LLMError):
                client.chat([])
        self.assertEqual(m.call_count, 2)  # 首次 + 一次重试

    def test_missing_content_raises(self):
        client = self._client()
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse({"choices": []})):
            with self.assertRaises(LLMError):
                client.chat([])


# ---------- Agent 闭环 ----------

class FakeLLM:
    """离线假模型：按脚本返回固定内容。"""

    def __init__(self, reply=None, error=None):
        self.reply = reply
        self.error = error
        self.calls = 0

    def chat(self, messages, json_mode=True, temperature=None):
        self.calls += 1
        if self.error:
            raise self.error
        return self.reply, {"model": "fake", "duration_ms": 1.0}


class TestGameAgent(unittest.TestCase):

    def _obs(self):
        return Observation.from_status(
            {"money": 1200, "food": 320, "population": 18}, success=True)

    def test_decide_valid_action(self):
        reply = '{"thought": "食物偏紧", "action": "add_resource", "params": {"resource": "food", "amount": 200}}'
        agent = GameAgent(FakeLLM(reply=reply))
        decision = agent.decide(self._obs())
        self.assertTrue(decision.ok)
        self.assertEqual(decision.action, "add_resource")
        self.assertEqual(decision.params["amount"], 200)
        self.assertEqual(decision.thought, "食物偏紧")
        self.assertEqual(decision.issues, [])

    def test_decide_invalid_action_marked_failed(self):
        reply = '{"thought": "x", "action": "delete_city", "params": {}}'
        agent = GameAgent(FakeLLM(reply=reply))
        decision = agent.decide(self._obs())
        self.assertFalse(decision.ok)
        self.assertEqual(decision.action, "")
        self.assertTrue(any("不在白名单" in x for x in decision.issues))

    def test_decide_llm_error_does_not_raise(self):
        agent = GameAgent(FakeLLM(error=LLMError("连接失败")))
        decision = agent.decide(self._obs())
        self.assertFalse(decision.ok)
        self.assertTrue(any("LLM 调用失败" in x for x in decision.issues))

    def test_decide_bad_json_marked_failed(self):
        agent = GameAgent(FakeLLM(reply="不是 JSON"))
        decision = agent.decide(self._obs())
        self.assertFalse(decision.ok)
        self.assertTrue(decision.issues)

    def test_history_capped(self):
        reply = '{"action": "wait", "params": {}}'
        agent = GameAgent(FakeLLM(reply=reply), max_history=2)
        for _ in range(5):
            agent.decide(self._obs())
        self.assertEqual(len(agent._history), 2)


if __name__ == "__main__":
    unittest.main()
