"""AI 骨架与修改器既有状态盘 / 工具层的桥接。

分三层：

- :func:`observe_from_provider`：状态盘缓存 → 统一 :class:`Observation`；
  通道不可用时给不可信空观测，不冒充可信局面。
- :class:`WorldToolExecutor`：白名单动作 → ``world_tools`` / Lua 通道。
  当前建议模式不触发执行；auto 模式由闭环调用。
- :func:`build_agent_from_config`：配置 ``ai`` 段 → ``OllamaClient`` + ``GameAgent``。

离线单测通过注入伪 provider / 伪 tools 验证映射，不连注入器、不加载模型。
"""

from ..resource_defs import RESOURCES
from .action_schema import ACTIONS
from .agent_loop import ActionExecutor, GameAgent
from .llm_client import OllamaClient
from .observation import Observation

# 资源字段名 → 游戏内 m_tbSource id（与 resource_defs 保持同源）
KEY_TO_ID = {r["key"]: r["id"] for r in RESOURCES}


def observe_from_provider(provider):
    """从 ``GameStatusProvider`` 缓存构造观测。

    provider 为 None / 本轮未成功 / 状态为空 → 返回不可信空观测。
    """
    if provider is None:
        return Observation.offline_empty()
    try:
        status, success = provider.get_latest()
    except Exception:
        return Observation.offline_empty()
    if not success or not isinstance(status, dict) or not status:
        return Observation.offline_empty()
    return Observation.from_status(status, success=True, source="cache")


class WorldToolExecutor(ActionExecutor):
    """把白名单动作映射到既有工具层。

    参数：
        tools: ``world_tools`` 模块或同接口 mock；None 时延迟导入真实模块。
        lua_runner: 资源通道执行函数 ``fn(code, timeout) -> (success, result)``；
                    None 时延迟用 ``lua_engine.execute_lua_safe``。
    """

    def __init__(self, tools=None, lua_runner=None):
        self._tools = tools
        self._lua_runner = lua_runner

    def _tool(self):
        if self._tools is None:
            from .. import world_tools
            self._tools = world_tools
        return self._tools

    def _run_lua(self, code, timeout=8.0):
        if self._lua_runner is None:
            from ..lua_engine import execute_lua_safe
            self._lua_runner = execute_lua_safe
        return self._lua_runner(code, timeout)

    def execute(self, action, params):
        """执行动作，返回 ``(是否成功, 结果说明)``。"""
        if action not in ACTIONS:
            return False, f"未知动作 {action}"
        handler = getattr(self, f"_do_{action}", None)
        if handler is None:
            return False, f"动作 {action} 未接入执行器"
        try:
            return handler(params)
        except Exception as e:
            return False, f"执行异常: {e}"

    # ---------- 各动作映射 ----------
    def _do_wait(self, params):
        return True, "等待一步"

    def _do_add_resource(self, params):
        key = params.get("resource")
        amount = params.get("amount")
        rid = KEY_TO_ID.get(key)
        if rid is None:
            return False, f"未知资源 {key}"
        from ..lua_engine import LUA_ADD_RESOURCE
        code = LUA_ADD_RESOURCE % (rid, int(amount))
        ok, result = self._run_lua(code)
        return bool(ok), str(result)

    def _do_add_reputation(self, params):
        ok, result = self._tool().add_reputation(int(params.get("amount", 0)))
        return bool(ok), str(result)

    def _do_collect_tax(self, params):
        ok, result = self._tool().pay_tax_now()
        return bool(ok), str(result)

    def _do_enable_tax_exempt(self, params):
        ok, result = self._tool().enable_tax_exempt()
        return bool(ok), str(result)

    def _do_disable_tax_exempt(self, params):
        ok, result = self._tool().disable_tax_exempt()
        return bool(ok), str(result)

    def _do_clear_disaster(self, params):
        kind = params.get("kind")
        tool = self._tool()
        if kind == "natural":
            ok, result = tool.clear_natural_disaster()
        elif kind == "manmade":
            ok, result = tool.clear_manmade_disaster()
        else:
            return False, f"未知灾害类型 {kind}"
        return bool(ok), str(result)

    def _do_unlock_industry_chain(self, params):
        ok, result = self._tool().unlock_industry_chain()
        return bool(ok), str(result)


def build_agent_from_config(config, executor=None):
    """按配置 ``ai`` 段构造 ``(GameAgent, ai_config)``。

    缺省键回落到 ``DEFAULT_CONFIG["ai"]``；executor 预留：auto 模式下闭环调用，
    建议模式传 None 即可。
    """
    from ..config import DEFAULT_CONFIG
    ai = {**DEFAULT_CONFIG.get("ai", {}), **(config or {}).get("ai", {})}
    client = OllamaClient(
        endpoint=ai.get("endpoint", "http://127.0.0.1:11434/v1/chat/completions"),
        model=ai.get("model", "qwen3-4b-local:latest"),
        api_key=ai.get("api_key", ""),
        temperature=ai.get("temperature", 0.3),
        timeout=ai.get("timeout", 30.0),
        max_retries=ai.get("max_retries", 2),
    )
    agent = GameAgent(client, max_history=ai.get("max_history", 6))
    if executor is not None:
        agent.executor = executor
    return agent, ai
