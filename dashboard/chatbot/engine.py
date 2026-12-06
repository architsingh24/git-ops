"""
Chatbot entry point: answer one message.

1. router.answer() picks the tier/model and gets the reply (see router.py).
2. The token usage and cost are recorded (see ../usage.py).
3. The reply is shaped for the web UI.
"""

from typing import Any, Callable, Dict, List, Optional

from ..limits import rate_limits
from ..usage import token_tracker
from . import router
from .models import MODEL_CATALOG, model_info


class AIEngine:
    """Routes each chat message through the adaptive router and records usage."""

    async def execute_query(
        self,
        prompt: str,
        model: str = "auto",
        api_keys: Optional[Dict[str, str]] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        out = await router.answer(prompt, api_keys or {}, requested=model or "auto",
                                  history=history, on_event=on_event)

        used = out["model"]
        tool_calls = out["tool_calls"]
        usage = out["usage"] or {}
        estimated = out["usage"] is None  # Smart Agent has no provider telemetry
        record = token_tracker.record_usage(
            model=used,
            user_prompt=prompt,
            tool_name=tool_calls[-1]["name"] if tool_calls else None,
            tool_data=[c["result"] for c in tool_calls] or None,
            ai_response=out["content"],
            prompt_tokens=None if estimated else usage.get("prompt_tokens", 0),
            completion_tokens=None if estimated else usage.get("completion_tokens", 0),
            latency_ms=out["latency_ms"],
            tool_calls=len(tool_calls),
            llm_calls=usage.get("llm_calls", 0),
            tier=out["route"]["used_tier"],
            cost_usd=usage.get("cost_usd"),
        )

        # Per-model message counts, for "about N more messages" (../limits.py).
        for m in (usage.get("by_model") or {}) or ([used] if usage.get("llm_calls") else []):
            if m in MODEL_CATALOG:
                rate_limits.note_message(m)

        content = out["content"] or "_The model returned no text._"
        return {
            "ok": True,
            "model": used,
            "model_name": model_info(used).get("label", used),
            "content": content,
            "route": out["route"],
            "fallbacks": out["fallbacks"],
            "tool_calls": tool_calls,
            # Kept for older UI code paths that show a single tool call.
            "tool_call": tool_calls[-1] if tool_calls else None,
            "usage": {
                "prompt_tokens": record["prompt_tokens"],
                "completion_tokens": record["completion_tokens"],
                "total_tokens": record["total_tokens"],
                "cost_usd": record["cost_usd"],
                "estimated": estimated,
            },
            "latency_ms": out["latency_ms"],
            "harness": out.get("harness"),
        }


ai_engine = AIEngine()
