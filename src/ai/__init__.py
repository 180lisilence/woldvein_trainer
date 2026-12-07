"""AI 代理接入包（建议模式骨架）。

模块：
    observation: 统一观测结构
    action_schema: 动作白名单与参数校验
    llm_client: 本地 Ollama（OpenAI 兼容）客户端
    agent_loop: 决策闭环骨架
    bridge: 状态盘 / 工具层 / 配置桥接
"""

from .observation import Observation, FIELD_LABELS, NUMERIC_FIELDS
from .action_schema import ACTIONS, validate_action, available_actions_text
from .llm_client import OllamaClient, LLMError, parse_json_content
from .agent_loop import GameAgent, Decision, ActionExecutor
from .bridge import (
    observe_from_provider,
    WorldToolExecutor,
    build_agent_from_config,
    KEY_TO_ID,
)

__all__ = [
    "Observation", "FIELD_LABELS", "NUMERIC_FIELDS",
    "ACTIONS", "validate_action", "available_actions_text",
    "OllamaClient", "LLMError", "parse_json_content",
    "GameAgent", "Decision", "ActionExecutor",
    "observe_from_provider", "WorldToolExecutor",
    "build_agent_from_config", "KEY_TO_ID",
]
