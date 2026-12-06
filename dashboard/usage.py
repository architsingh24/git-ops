"""
Real-time Token and Cost Tracking System.
Tracks prompt tokens, completion tokens, costs, and request history per session.
"""

import time
from typing import Any, Dict, List, Optional

from .chatbot.models import MODEL_CATALOG, SMART_AGENT, SMART_AGENT_INFO

# Pricing per million tokens ($), taken from the router's model catalog.
MODEL_PRICING = {
    model_id: {"input_per_m": m["input_per_m"], "output_per_m": m["output_per_m"], "display_name": m["label"]}
    for model_id, m in {**MODEL_CATALOG, SMART_AGENT: SMART_AGENT_INFO}.items()
}


def estimate_tokens(text: str) -> int:
    """Estimates token count from text using the standard rule of thumb (~4 chars / token)."""
    if not text:
        return 0
    # Average 4 chars per token in English, with punctuation adjustment
    return max(1, int(len(text) / 3.8))


class TokenTracker:
    def __init__(self):
        self.reset()

    def reset(self):
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_tokens = 0
        self.total_cost_usd = 0.0
        self.total_requests = 0
        self.total_tool_calls = 0
        self.history: List[Dict[str, Any]] = []
        self.per_model_tokens: Dict[str, Dict[str, Any]] = {}

    def calculate_cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        pricing = MODEL_PRICING.get(model, {"input_per_m": 0.0, "output_per_m": 0.0})
        prompt_cost = (prompt_tokens / 1_000_000) * pricing["input_per_m"]
        completion_cost = (completion_tokens / 1_000_000) * pricing["output_per_m"]
        return round(prompt_cost + completion_cost, 6)

    def record_usage(
        self,
        model: str,
        user_prompt: str,
        tool_name: Optional[str],
        tool_data: Any,
        ai_response: str,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
        latency_ms: float = 0.0,
        tool_calls: Optional[int] = None,
        llm_calls: int = 1,
        tier: Optional[int] = None,
        cost_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Records a completed interaction and calculates token statistics."""
        # Calculate tokens if not provided directly by the AI provider
        if prompt_tokens is None:
            # Estimate prompt tokens from user prompt + tool payload
            tool_text = str(tool_data) if tool_data else ""
            prompt_tokens = estimate_tokens(user_prompt) + estimate_tokens(tool_text) + 250  # 250 system prompt overhead

        if completion_tokens is None:
            completion_tokens = estimate_tokens(ai_response)

        total_req_tokens = prompt_tokens + completion_tokens
        if cost_usd is None:  # given when one request used several models (the harness)
            cost_usd = self.calculate_cost(model, prompt_tokens, completion_tokens)

        # Update cumulative totals
        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_tokens += total_req_tokens
        self.total_cost_usd = round(self.total_cost_usd + cost_usd, 6)
        self.total_requests += 1
        self.total_tool_calls += tool_calls if tool_calls is not None else (1 if tool_name else 0)

        # Update per-model stats
        if model not in self.per_model_tokens:
            self.per_model_tokens[model] = {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "requests": 0,
            }
        self.per_model_tokens[model]["prompt_tokens"] += prompt_tokens
        self.per_model_tokens[model]["completion_tokens"] += completion_tokens
        self.per_model_tokens[model]["total_tokens"] += total_req_tokens
        self.per_model_tokens[model]["cost_usd"] = round(
            self.per_model_tokens[model]["cost_usd"] + cost_usd, 6
        )
        self.per_model_tokens[model]["requests"] += 1
        self.per_model_tokens[model]["llm_calls"] = self.per_model_tokens[model].get("llm_calls", 0) + llm_calls

        record = {
            "id": len(self.history) + 1,
            "timestamp": time.time(),
            "model": model,
            "model_name": MODEL_PRICING.get(model, {}).get("display_name", model),
            "tool_name": tool_name,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_req_tokens,
            "cost_usd": cost_usd,
            "latency_ms": round(latency_ms, 2),
            "tier": tier,
            "tool_calls": tool_calls,
            "llm_calls": llm_calls,
        }
        self.history.append(record)

        return record

    def get_summary(self) -> Dict[str, Any]:
        """Returns overall token dashboard metrics."""
        avg_tokens = (
            round(self.total_tokens / self.total_requests, 1)
            if self.total_requests > 0
            else 0
        )
        return {
            "total_tokens": self.total_tokens,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_cost_usd": self.total_cost_usd,
            "total_requests": self.total_requests,
            "total_tool_calls": self.total_tool_calls,
            "avg_tokens_per_request": avg_tokens,
            "per_model": self.per_model_tokens,
            "recent_history": self.history[-10:],
        }


# Singleton tracker instance
token_tracker = TokenTracker()
