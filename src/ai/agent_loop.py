"""建议模式 Agent 闭环骨架。

流程：观测 → 组装提示 → LLM 规划 → 解析 → 白名单校验 → 产出 :class:`Decision`。

当前为**建议模式**：只产出建议动作，不直接执行。执行器以
:class:`ActionExecutor` 抽象预留，真机阶段再接 ``game_context`` / ``world_tools``。
"""

from dataclasses import dataclass, field

from .action_schema import available_actions_text, validate_action
from .llm_client import LLMError, parse_json_content
from .observation import Observation

SYSTEM_PROMPT = """你是《平野孤鸿》城建经营游戏的决策助手。
根据当前局面观测，从下方可用动作中选择一个最合理的下一步动作。

输出要求：
- 只输出一个 JSON 对象：{"thought": "简短推理", "action": "动作名", "params": {参数}}；
- action 必须取自可用动作清单，参数严格符合清单约束；
- 局面不明或没有合适动作时，选择 wait；
- 不要输出 JSON 以外的任何解释。

"""


@dataclass
class Decision:
    """一轮决策结果。

    属性：
        thought: 模型给出的简短推理
        action: 校验通过的动作名（未通过为空）
        params: 校验通过的参数（未通过为空 dict）
        issues: 错误 / 警告列表
        ok: 是否为合法可执行建议
        trustworthy: 本轮观测是否可信
        raw: 模型原始文本
    """

    thought: str = ""
    action: str = ""
    params: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)
    ok: bool = False
    trustworthy: bool = True
    raw: str = ""


class ActionExecutor:
    """执行器抽象（真机阶段实现）。

    实现 :meth:`execute` 后，auto 模式下由闭环调用；建议模式不经过这里。
    """

    def execute(self, action: str, params: dict):
        """返回 ``(是否成功, 结果说明)``。"""
        raise NotImplementedError


class GameAgent:
    """本地模型驱动的城建决策 Agent（建议模式）。"""

    def __init__(self, client, max_history=6):
        self.client = client
        self.max_history = int(max_history)
        self._history = []  # 最近 N 步: {"observation": payload, "decision": Decision}

    # ---------- 历史 ----------
    def _remember(self, observation: Observation, decision: Decision):
        self._history.append({
            "observation": observation.to_payload(mark_missing=False),
            "decision": {"action": decision.action, "params": decision.params,
                         "thought": decision.thought},
        })
        if len(self._history) > self.max_history:
            self._history.pop(0)

    def _history_text(self):
        if not self._history:
            return ""
        lines = ["最近几步回顾："]
        for i, item in enumerate(self._history, 1):
            d = item["decision"]
            lines.append(f"{i}. 动作={d['action']} 参数={d['params']} 推理={d['thought']}")
        return "\n".join(lines)

    # ---------- 决策 ----------
    def decide(self, observation: Observation) -> Decision:
        """根据一轮观测产出决策；LLM / 解析 / 校验失败都收敛为 ok=False。"""
        system = SYSTEM_PROMPT + available_actions_text()

        obs_lines = "\n".join(observation.to_prompt_lines())
        history_text = self._history_text()
        user_parts = ["当前局面：", obs_lines]
        if history_text:
            user_parts.append(history_text)
        user_parts.append("请给出下一步动作。")
        user_message = "\n".join(user_parts)

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ]

        decision = Decision(trustworthy=observation.trustworthy)

        try:
            content, _meta = self.client.chat(messages, json_mode=True)
        except LLMError as e:
            decision.issues.append(f"LLM 调用失败: {e}")
            self._remember(observation, decision)
            return decision

        decision.raw = content

        try:
            obj = parse_json_content(content)
        except LLMError as e:
            decision.issues.append(str(e))
            self._remember(observation, decision)
            return decision

        decision.thought = obj.get("thought") or ""
        validated, issues = validate_action(obj)
        decision.issues.extend(issues)

        if validated is not None:
            decision.action = validated["action"]
            decision.params = validated["params"]
            decision.ok = True

        self._remember(observation, decision)
        return decision
