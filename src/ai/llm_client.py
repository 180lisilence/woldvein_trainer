"""本地 Ollama（OpenAI 兼容）LLM 客户端。

默认模型 ``qwen3-4b-local:latest``；仅依赖标准库 ``urllib``，不引入第三方 HTTP 库。
连接失败 / 超时 / 协议错误统一归一为 :class:`LLMError`，不把原始 urllib 异常抛穿。

用法：

    client = OllamaClient(endpoint="http://127.0.0.1:11434/v1/chat/completions",
                          model="qwen3-4b-local:latest")
    text, meta = client.chat([{"role": "user", "content": "局面…"}])
"""

import json
import time
import urllib.error
import urllib.request


class LLMError(Exception):
    """LLM 调用 / 解析失败的归一异常。"""


def parse_json_content(text):
    """从模型文本中提取并解析 JSON 对象。

    容忍：
        - ```json ... ``` 围栏包裹；
        - 前后多余解释文字；
        - 单段被截断时取首个 ``{ ... }`` 平衡块。

    返回：解析后的 dict；失败抛 :class:`LLMError`。
    """
    if not isinstance(text, str) or not text.strip():
        raise LLMError("模型返回为空")

    cleaned = text.strip()
    # 去除 markdown 代码围栏
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()

    # 优先整体解析
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    # 提取首个平衡花括号块
    start = cleaned.find("{")
    if start < 0:
        raise LLMError("响应中未找到 JSON 对象")
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                block = cleaned[start:i + 1]
                try:
                    obj = json.loads(block)
                    if isinstance(obj, dict):
                        return obj
                except json.JSONDecodeError as e:
                    raise LLMError(f"JSON 解析失败: {e}")
                raise LLMError("JSON 结构非对象")
    raise LLMError("JSON 括号未闭合")


class OllamaClient:
    """OpenAI 兼容 chat/completions 客户端（默认对接本地 Ollama）。"""

    def __init__(self, endpoint, model, api_key="", temperature=0.3,
                 timeout=30.0, max_retries=2):
        self.endpoint = endpoint
        self.model = model
        self.api_key = api_key or ""
        self.temperature = temperature
        self.timeout = float(timeout)
        self.max_retries = int(max_retries)

    # ---------- 内部请求 ----------
    def _post(self, payload):
        """发起一次 POST，返回上游解析后的 dict；失败抛 LLMError。"""
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key

        req = urllib.request.Request(
            self.endpoint, data=data, headers=headers, method="POST")

        last_err = None
        for attempt in range(self.max_retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    raise LLMError(f"上游返回非 JSON: {body[:200]}")
            except urllib.error.HTTPError as e:
                # 4xx 不重试；5xx / 网络层重试
                raw = ""
                try:
                    raw = e.read().decode("utf-8", errors="replace")
                except Exception:
                    pass
                status = e.code
                if 400 <= status < 500:
                    raise LLMError(f"HTTP {status}: {self._upstream_msg(raw) or e.reason}")
                last_err = LLMError(f"HTTP {status}: {self._upstream_msg(raw) or e.reason}")
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_err = LLMError(f"连接失败: {e}")

            if attempt < self.max_retries:
                time.sleep(0.5 * (attempt + 1))
            else:
                break

        raise last_err or LLMError("请求失败")

    @staticmethod
    def _upstream_msg(raw):
        """从上游错误体里提取可读 message。"""
        if not raw:
            return ""
        try:
            j = json.loads(raw)
            return j.get("message") or j.get("error", {}).get("message") or j.get("detail") or ""
        except json.JSONDecodeError:
            return raw[:200]

    # ---------- 对外 ----------
    def chat(self, messages, json_mode=True, temperature=None):
        """调用对话接口。

        参数：
            messages: OpenAI 风格 messages 列表
            json_mode: 预留（本地 Ollama 以解析容错为准）
            temperature: 覆盖实例默认温度

        返回：
            ``(content_text, meta)``；meta 含 model / 耗时 / usage 等。
        """
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "stream": False,
        }

        t0 = time.time()
        data = self._post(payload)
        cost_ms = round((time.time() - t0) * 1000, 1)

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("响应缺少 choices[0].message.content")

        if content is None:
            content = ""

        meta = {
            "model": data.get("model", self.model),
            "duration_ms": cost_ms,
            "usage": data.get("usage"),
            "raw": data,
        }
        return content, meta
