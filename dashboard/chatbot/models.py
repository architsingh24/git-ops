"""
Every AI model the chatbot can use: provider, tier and price.

Tier 0 = the local Smart Agent (free), Tier 1 = fast and cheap models,
Tier 2 = strong reasoning models. Change model IDs or prices here only.
"""

from typing import Any, Dict

# ---------------------------------------------------------------------------
# Model catalog: tier, provider, pricing ($ per 1M tokens).
# Tier 1 = fast/cheap, Tier 2 = frontier reasoning. Tier 0 is the local
# deterministic agent and lives outside this table.
# Update model IDs / prices here only; everything else reads from it.
#
# Checked against the providers' own pricing/deprecation pages on 2026-12-03:
#   - Gemini 2.5 Flash/Pro were shut down 2026-12-01 (replaced below).
#   - Groq's Llama 3.3 70B was retired for free/developer tiers (replaced below).
#   - OpenAI's dated gpt-4o snapshots retire 2027-01-14; the gpt-4o alias is
#     still listed. Gemini 3.8 Flash is $0.75/$3.75 until 2026-12-31, then
#     $1.50/$7.50; the later price is used so costs aren't under-reported.
# Run scripts/check_models.py with your keys to confirm each still answers.
# ---------------------------------------------------------------------------
MODEL_CATALOG: Dict[str, Dict[str, Any]] = {
    # Anthropic
    "claude-haiku-5-5": {"provider": "anthropic", "tier": 1, "label": "Claude Haiku 5.5", "input_per_m": 0.10, "output_per_m": 0.50},
    "claude-opus-5-5": {"provider": "anthropic", "tier": 2, "label": "Claude Opus 5.5", "input_per_m": 4.00, "output_per_m": 20.00},
    # OpenAI
    "gpt-6-luna": {"provider": "openai", "tier": 1, "label": "GPT-6 Luna", "input_per_m": 0.10, "output_per_m": 0.50},
    "gpt-4o": {"provider": "openai", "tier": 2, "label": "GPT-4o", "input_per_m": 2.50, "output_per_m": 10.00},
    # Google
    "gemini-3.5-flash-lite": {"provider": "gemini", "tier": 1, "label": "Gemini 3.5 Flash-Lite", "input_per_m": 0.30, "output_per_m": 2.50},
    "gemini-3.8-flash": {"provider": "gemini", "tier": 2, "label": "Gemini 3.8 Flash", "input_per_m": 1.50, "output_per_m": 7.50},
    # Groq
    "gpt-oss-120b": {"provider": "groq", "tier": 1, "label": "Groq GPT-OSS 120B", "api_model": "openai/gpt-oss-120b", "input_per_m": 0.33, "output_per_m": 0.71},
    # Local
    "ollama": {"provider": "ollama", "tier": 1, "label": "Ollama (local)", "api_model": "llama3.1", "input_per_m": 0.0, "output_per_m": 0.0},
}

SMART_AGENT = "smart-agent"
SMART_AGENT_INFO = {"provider": "local", "tier": 0, "label": "Smart Agent (local, free)", "input_per_m": 0.0, "output_per_m": 0.0}

PROVIDER_KEY = {"anthropic": "anthropic", "openai": "openai", "gemini": "gemini", "groq": "groq"}


def model_info(model_id: str) -> Dict[str, Any]:
    return SMART_AGENT_INFO if model_id == SMART_AGENT else MODEL_CATALOG.get(model_id, {})


def is_available(model_id: str, api_keys: Dict[str, str]) -> bool:
    if model_id == SMART_AGENT:
        return True
    info = MODEL_CATALOG.get(model_id)
    if not info:
        return False
    if info["provider"] == "ollama":
        return bool(api_keys.get("ollama_url"))
    return bool(api_keys.get(PROVIDER_KEY[info["provider"]]))
