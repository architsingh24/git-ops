"""
LLM provider adapters behind one small interface, plus the model catalog.

Every adapter runs a tool-calling conversation the same way:

    session = make_session(model_id, api_keys, system_prompt, tools)
    session.add_user(prompt)
    turn = await session.step()            # -> Turn(text, tool_calls, usage)
    session.add_tool_results([...])        # feed observations back
    turn = await session.step(allow_tools=False)   # force a final answer

so the recursive harness never needs to know which vendor it is talking to.
Token usage comes from each provider's own response (exact telemetry).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from ..limits import rate_limits
from .models import MODEL_CATALOG, is_available, model_info

REQUEST_TIMEOUT = 90.0


class ProviderError(Exception):
    """The model call failed (network, auth, refusal, bad response)."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class Turn:
    text: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class ToolResult:
    call: ToolCall
    content: Dict[str, Any]
    is_error: bool = False


def _dumps(obj: Any) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False)


class LLMSession:
    model_id: str

    def add_user(self, text: str) -> None: ...
    def add_history(self, history: List[Dict[str, str]]) -> None: ...
    async def step(self, allow_tools: bool = True) -> Turn: ...
    def add_tool_results(self, results: List[ToolResult]) -> None: ...


# ---------------------------------------------------------------------------
# Anthropic (official SDK)
# ---------------------------------------------------------------------------
class AnthropicSession(LLMSession):
    def __init__(self, model_id: str, api_key: str, system: str, tools: List[Dict[str, Any]]):
        import anthropic  # imported lazily so the dashboard runs without it

        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=REQUEST_TIMEOUT)
        self.model_id = model_id
        self.system = system
        self.tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
            for t in tools
        ]
        self.messages: List[Dict[str, Any]] = []

    def add_history(self, history):
        for m in history:
            self.messages.append({"role": m["role"], "content": m["content"]})

    def add_user(self, text):
        self.messages.append({"role": "user", "content": text})

    async def step(self, allow_tools=True):
        tier2 = model_info(self.model_id).get("tier") == 2
        params: Dict[str, Any] = dict(
            model=self.model_id,
            max_tokens=16000,
            system=self.system,
            messages=self.messages,
            tools=self.tools,
            tool_choice={"type": "auto"} if allow_tools else {"type": "none"},
            output_config={"effort": "medium" if tier2 else "low"},
        )
        A = self._anthropic
        try:
            # with_raw_response keeps the HTTP headers, which carry the
            # account's rate limits (dashboard/limits.py).
            if self.model_id == "claude-opus-5-5":
                # Server-side refusal fallback: if Opus declines, the API reruns
                # the request on a fallback model inside the same call.
                raw = await self.client.beta.messages.with_raw_response.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
                )
            else:
                raw = await self.client.messages.with_raw_response.create(**params)
            rate_limits.observe(self.model_id, raw.headers, raw.status_code)
            resp = await raw.parse()
        except A.AuthenticationError as e:
            raise ProviderError(f"Anthropic rejected the API key: {e.message}") from e
        except A.RateLimitError as e:
            rate_limits.observe(self.model_id, e.response.headers, 429, e.body if isinstance(e.body, dict) else None)
            raise ProviderError("Anthropic rate limit hit") from e
        except A.APIStatusError as e:
            raise ProviderError(f"Anthropic API error {e.status_code}: {e.message}") from e
        except A.APIConnectionError as e:
            raise ProviderError("Could not reach the Anthropic API") from e

        if resp.stop_reason == "refusal":
            raise ProviderError("Anthropic declined this request (refusal)")

        # Keep the full content (thinking + tool_use blocks) for the next turn.
        self.messages.append({"role": "assistant", "content": resp.content})
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, dict(b.input or {})) for b in resp.content if b.type == "tool_use"]
        u = resp.usage
        prompt = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
        rate_limits.count(self.model_id, prompt, u.output_tokens or 0)
        return Turn(text, calls if allow_tools else [], prompt, u.output_tokens or 0)

    def add_tool_results(self, results):
        self.messages.append({
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": r.call.id, "content": _dumps(r.content), "is_error": r.is_error}
                for r in results
            ],
        })


# ---------------------------------------------------------------------------
# OpenAI-compatible chat completions (OpenAI, Groq, Ollama)
# ---------------------------------------------------------------------------
class OpenAICompatSession(LLMSession):
    def __init__(self, model_id: str, base_url: str, api_key: Optional[str], api_model: str,
                 system: str, tools: List[Dict[str, Any]], vendor: str):
        self.model_id = model_id
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.headers = {"Content-Type": "application/json"}
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
        self.api_model = api_model
        self.vendor = vendor
        self.tools = [{"type": "function", "function": t} for t in tools]
        self.messages: List[Dict[str, Any]] = [{"role": "system", "content": system}]

    def add_history(self, history):
        self.messages.extend({"role": m["role"], "content": m["content"]} for m in history)

    def add_user(self, text):
        self.messages.append({"role": "user", "content": text})

    async def step(self, allow_tools=True):
        body = {"model": self.api_model, "messages": self.messages, "tools": self.tools,
                "tool_choice": "auto" if allow_tools else "none"}
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                resp = await client.post(self.url, headers=self.headers, json=body)
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not reach {self.vendor}: {type(e).__name__}") from e
        rate_limits.observe(self.model_id, resp.headers, resp.status_code, _body(resp))
        data = _json_or_error(resp, self.vendor)
        try:
            msg = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"{self.vendor} returned an unexpected response") from e

        self.messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        calls = []
        for tc in msg.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_invalid_json": tc["function"].get("arguments")}
            calls.append(ToolCall(tc["id"], tc["function"]["name"], args))
        usage = data.get("usage") or {}
        rate_limits.count(self.model_id, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
        return Turn(msg.get("content") or "", calls if allow_tools else [],
                    usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))

    def add_tool_results(self, results):
        for r in results:
            self.messages.append({"role": "tool", "tool_call_id": r.call.id, "content": _dumps(r.content)})


# ---------------------------------------------------------------------------
# Google Gemini (REST generateContent with function calling)
# ---------------------------------------------------------------------------
class GeminiSession(LLMSession):
    def __init__(self, model_id: str, api_key: str, system: str, tools: List[Dict[str, Any]]):
        self.model_id = model_id
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
        self.headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        self.system = system
        self.tools = [{"functionDeclarations": [
            {"name": t["name"], "description": t["description"], "parameters": t["parameters"]} for t in tools
        ]}]
        self.contents: List[Dict[str, Any]] = []
        self._n = 0

    def add_history(self, history):
        for m in history:
            self.contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]})

    def add_user(self, text):
        self.contents.append({"role": "user", "parts": [{"text": text}]})

    async def step(self, allow_tools=True):
        body = {
            "systemInstruction": {"parts": [{"text": self.system}]},
            "contents": self.contents,
            "tools": self.tools,
            "toolConfig": {"functionCallingConfig": {"mode": "AUTO" if allow_tools else "NONE"}},
        }
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                resp = await client.post(self.url, headers=self.headers, json=body)
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not reach Gemini: {type(e).__name__}") from e
        rate_limits.observe(self.model_id, resp.headers, resp.status_code, _body(resp))
        data = _json_or_error(resp, "Gemini")
        try:
            content = data["candidates"][0]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError("Gemini returned no candidate (possibly blocked)") from e

        self.contents.append(content)
        text, calls = "", []
        for part in content.get("parts", []):
            if "text" in part:
                text += part["text"]
            if "functionCall" in part:
                self._n += 1
                fc = part["functionCall"]
                calls.append(ToolCall(f"call_{self._n}", fc["name"], dict(fc.get("args") or {})))
        usage = data.get("usageMetadata") or {}
        rate_limits.count(self.model_id, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0))
        return Turn(text, calls if allow_tools else [],
                    usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0))

    def add_tool_results(self, results):
        self.contents.append({"role": "user", "parts": [
            {"functionResponse": {"name": r.call.name, "response": r.content}} for r in results
        ]})


def _body(resp: httpx.Response) -> Any:
    """The JSON body of an error reply (it may name the quota that was hit), else None."""
    if resp.status_code < 400:
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def _json_or_error(resp: httpx.Response, vendor: str) -> Dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        raise ProviderError(f"{vendor} returned HTTP {resp.status_code} with a non-JSON body")
    if resp.status_code >= 400:
        err = data.get("error") if isinstance(data, dict) else None
        msg = (err.get("message") if isinstance(err, dict) else err) or f"HTTP {resp.status_code}"
        raise ProviderError(f"{vendor} error: {str(msg)[:200]}")
    return data


def make_session(model_id: str, api_keys: Dict[str, str], system: str, tools: List[Dict[str, Any]]) -> LLMSession:
    info = MODEL_CATALOG.get(model_id)
    if not info or not is_available(model_id, api_keys):
        raise ProviderError(f"Model {model_id} is not available (missing API key?)")
    p = info["provider"]
    if p == "anthropic":
        return AnthropicSession(model_id, api_keys["anthropic"], system, tools)
    if p == "openai":
        return OpenAICompatSession(model_id, "https://api.openai.com/v1", api_keys["openai"], model_id, system, tools, "OpenAI")
    if p == "groq":
        return OpenAICompatSession(model_id, "https://api.groq.com/openai/v1", api_keys["groq"], info["api_model"], system, tools, "Groq")
    if p == "ollama":
        base = api_keys.get("ollama_url", "http://localhost:11434").rstrip("/") + "/v1"
        return OpenAICompatSession(model_id, base, None, info["api_model"], system, tools, "Ollama")
    if p == "gemini":
        return GeminiSession(model_id, api_keys["gemini"], system, tools)
    raise ProviderError(f"Unknown provider for {model_id}")
