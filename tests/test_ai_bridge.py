"""AI 桥接层离线单测（不连注入器、不联网、不加载模型）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ai.bridge import (
    observe_from_provider,
    WorldToolExecutor,
    build_agent_from_config,
    KEY_TO_ID,
)


class FakeProvider:
    def __init__(self, status, success):
        self._status = status
        self._success = success

    def get_latest(self):
        return self._status, self._success


class RaisingProvider:
    def get_latest(self):
        raise RuntimeError("通道异常")


class FakeTools:
    def __init__(self):
        self.calls = []

    def add_reputation(self, amount):
        self.calls.append(("add_reputation", amount))
        return True, "[成功] 知名度"

    def pay_tax_now(self):
        self.calls.append(("pay_tax_now",))
        return True, "[成功] 收税"

    def enable_tax_exempt(self):
        self.calls.append(("enable_tax_exempt",))
        return True, "[成功] 免税"

    def disable_tax_exempt(self):
        self.calls.append(("disable_tax_exempt",))
        return True, "[成功] 恢复税收"

    def clear_natural_disaster(self):
        self.calls.append(("clear_natural",))
        return True, "[成功] 天灾"

    def clear_manmade_disaster(self):
        self.calls.append(("clear_manmade",))
        return True, "[成功] 人祸"

    def unlock_industry_chain(self):
        self.calls.append(("unlock_industry",))
        return True, "[成功] 产业链"


# ---------- 观测源 ----------

class TestObserveFromProvider(unittest.TestCase):

    def test_none_provider_is_offline(self):
        obs = observe_from_provider(None)
        self.assertFalse(obs.trustworthy)
        self.assertEqual(obs.source, "offline")

    def test_success_status_maps_fields(self):
        obs = observe_from_provider(FakeProvider({"money": 999, "food": 10}, True))
        self.assertTrue(obs.trustworthy)
        self.assertEqual(obs.source, "cache")
        self.assertEqual(obs.get("money"), 999)
        self.assertIn("mineral", obs.missing)

    def test_failure_is_offline(self):
        obs = observe_from_provider(FakeProvider({"money": 1}, False))
        self.assertFalse(obs.trustworthy)

    def test_empty_status_is_offline(self):
        obs = observe_from_provider(FakeProvider({}, True))
        self.assertFalse(obs.trustworthy)

    def test_raising_provider_is_offline(self):
        obs = observe_from_provider(RaisingProvider())
        self.assertFalse(obs.trustworthy)


# ---------- 执行器映射 ----------

class TestWorldToolExecutor(unittest.TestCase):

    def setUp(self):
        self.tools = FakeTools()
        self.lua_calls = []

        def fake_lua(code, timeout=8.0):
            self.lua_calls.append(code)
            return True, "[成功] 资源"

        self.executor = WorldToolExecutor(tools=self.tools, lua_runner=fake_lua)

    def test_wait_does_not_call_tool(self):
        ok, msg = self.executor.execute("wait", {})
        self.assertTrue(ok)
        self.assertEqual(self.tools.calls, [])
        self.assertEqual(self.lua_calls, [])

    def test_add_resource_maps_key_to_id(self):
        ok, _ = self.executor.execute("add_resource", {"resource": "money", "amount": 1000000})
        self.assertTrue(ok)
        self.assertEqual(len(self.lua_calls), 1)
        self.assertIn(str(KEY_TO_ID["money"]), self.lua_calls[0])
        self.assertIn("1000000", self.lua_calls[0])

    def test_add_resource_essence_id(self):
        ok, _ = self.executor.execute("add_resource", {"resource": "essence", "amount": 50})
        self.assertTrue(ok)
        self.assertIn(str(KEY_TO_ID["essence"]), self.lua_calls[0])

    def test_add_resource_unknown_key_rejected(self):
        ok, msg = self.executor.execute("add_resource", {"resource": "brick", "amount": 1})
        self.assertFalse(ok)
        self.assertEqual(self.lua_calls, [])

    def test_add_reputation_passes_amount(self):
        ok, _ = self.executor.execute("add_reputation", {"amount": 888})
        self.assertTrue(ok)
        self.assertIn(("add_reputation", 888), self.tools.calls)

    def test_collect_tax_maps_to_pay_tax_now(self):
        ok, _ = self.executor.execute("collect_tax", {})
        self.assertTrue(ok)
        self.assertIn(("pay_tax_now",), self.tools.calls)

    def test_tax_exempt_toggle(self):
        self.executor.execute("enable_tax_exempt", {})
        self.executor.execute("disable_tax_exempt", {})
        self.assertIn(("enable_tax_exempt",), self.tools.calls)
        self.assertIn(("disable_tax_exempt",), self.tools.calls)

    def test_clear_disaster_dispatch(self):
        self.executor.execute("clear_disaster", {"kind": "natural"})
        self.executor.execute("clear_disaster", {"kind": "manmade"})
        self.assertIn(("clear_natural",), self.tools.calls)
        self.assertIn(("clear_manmade",), self.tools.calls)

    def test_clear_disaster_unknown_kind(self):
        ok, _ = self.executor.execute("clear_disaster", {"kind": "alien"})
        self.assertFalse(ok)

    def test_unlock_industry_chain(self):
        ok, _ = self.executor.execute("unlock_industry_chain", {})
        self.assertTrue(ok)
        self.assertIn(("unlock_industry",), self.tools.calls)

    def test_unknown_action_rejected(self):
        ok, _ = self.executor.execute("self_destruct", {})
        self.assertFalse(ok)

    def test_tool_exception_does_not_propagate(self):
        def boom(*a, **k):
            raise RuntimeError("通道炸了")
        self.tools.pay_tax_now = boom
        ok, msg = self.executor.execute("collect_tax", {})
        self.assertFalse(ok)
        self.assertIn("执行异常", msg)


# ---------- 配置工厂 ----------

class TestBuildAgent(unittest.TestCase):

    def test_default_config(self):
        agent, ai = build_agent_from_config({})
        self.assertEqual(agent.client.model, "qwen3-4b-local:latest")
        self.assertIn("11434", agent.client.endpoint)
        self.assertEqual(agent.max_history, 6)
        self.assertEqual(ai["mode"], "suggest")

    def test_custom_config_overrides(self):
        cfg = {"ai": {"model": "qwen3-4b-think:latest", "max_history": 3,
                      "temperature": 0.5, "timeout": 15.0}}
        agent, ai = build_agent_from_config(cfg)
        self.assertEqual(agent.client.model, "qwen3-4b-think:latest")
        self.assertEqual(agent.client.temperature, 0.5)
        self.assertEqual(agent.max_history, 3)
        self.assertEqual(agent.client.timeout, 15.0)

    def test_executor_attached_when_given(self):
        executor = WorldToolExecutor(tools=FakeTools())
        agent, _ = build_agent_from_config({}, executor=executor)
        self.assertIs(agent.executor, executor)


if __name__ == "__main__":
    unittest.main()
