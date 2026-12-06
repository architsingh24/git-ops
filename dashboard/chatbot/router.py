"""
Adaptive model router for the chatbot (see AI_ROUTING_RECURSIVE_HARNESS_AND_TOKENOMICS.md §1).

Each message is classified into a tier, and the chatbot picks the model on its
own:

  Tier 0  deterministic git/GitHub actions   -> local Smart Agent ($0)
  Tier 1  retrieval, search, summaries        -> fast/cheap model
  Tier 2  debugging, audits, deep comparisons -> frontier reasoning model

Within a tier, the first model whose API key is saved wins. If that model call
fails, the router falls through to the next candidate (FrugalGPT-style
cascade) and finally to the local Smart Agent, so a message always gets an
answer.

The model may call MCP tools for up to MAX_TOOL_ROUNDS rounds (so "clone X and
list its branches" works), then writes the answer from the results. The Smart
Agent splits such requests into steps itself.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..mcp_tools.registry import TOOL_REGISTRY
from ..mcp_tools.runner import mcp_manager
from . import directives, intent
from .models import MODEL_CATALOG, SMART_AGENT, is_available, model_info
from .providers import ProviderError, ToolResult, make_session
from . import harness  # noqa: E402  (harness imports this module too)

# Candidate order per tier, as in the design doc's decision matrix.
TIER_CANDIDATES = {
    1: ["gpt-oss-120b", "gemini-3.5-flash-lite", "gpt-6-luna", "claude-haiku-5-5"],
    2: ["claude-opus-5-5", "gpt-4o", "gemini-3.8-flash"],
}

TIER_LABELS = {0: "Tier 0 · Deterministic", 1: "Tier 1 · Fast", 2: "Tier 2 · Reasoning"}

TIER0_PATTERNS = [
    r"^(please\s+)?(clone|pull|checkout|switch to)\b",
    r"\b(list|show)\s+(the\s+)?branches\b",
    r"\b(git status|show status|working tree status)\b",
    r"^(list|show)\s+(the\s+)?(last\s+\d+\s+)?(commits|open issues|issues|pull requests|prs)\b",
    r"^(get|show)\s+(the\s+)?(license|topics|releases|languages|stats)\b",
]

TIER2_KEYWORDS = [
    "conflict", "debug", "root cause", "memory leak", "security", "vulnerab",
    "audit", "refactor", "why did", "why does", "explain the difference",
    "architecture", "review", "regression", "trade-off", "tradeoff", "compare",
]

LONG_PROMPT_WORDS = 45

SYSTEM_PROMPT = (
    "You are GitOps AI, an assistant for Git and GitHub work. You can call tools "
    "that search GitHub, read repository metadata, and inspect repositories cloned "
    "into a sandboxed local workspace (clone, pull, branches, commits, diffs, status, "
    "issues, pull requests). Repositories in the workspace are addressed by their "
    "folder name, which is 'owner__repo'. Call the tools you need, then answer from "
    "their results. Be concise and use Markdown. If a tool fails, say what failed "
    "and what the user can do next. Never invent data a tool did not return."
)

MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_CHARS = 2000
MAX_TOOL_RESULT_CHARS = 12000
MAX_TOOL_ROUNDS = 3


@dataclass
class RouteDecision:
    tier: int
    model: str
    reason: str
    candidates: List[str] = field(default_factory=list)
    requested: str = "auto"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier,
            "tier_label": TIER_LABELS[self.tier],
            "model": self.model,
            "reason": self.reason,
            "requested": self.requested,
        }


def classify(prompt: str) -> tuple[int, str]:
    """Return (tier, reason) for a user message.

    Uses the trained intent model (intent.py, trained by ml/train.py). Falls
    back to the keyword rules if the model file is missing or unsure.
    """
    if len(prompt.split()) > LONG_PROMPT_WORDS:
        return 2, "long, detailed request"
    pred = intent.predict(prompt)
    # Below the model's confidence bar (picked in training) the keyword rules decide.
    if pred and pred.tier_confident:
        return pred.tier, f"trained model, {pred.tier_conf:.0%} sure"
    tier, reason = classify_rules(prompt)
    return tier, reason if pred is None else f"{reason} (model unsure)"


def classify_rules(prompt: str) -> tuple[int, str]:
    """The original keyword rules (the baseline in evals/)."""
    p = prompt.lower().strip()
    hits = [k for k in TIER2_KEYWORDS if k in p]
    if hits:
        return 2, f"needs reasoning ({hits[0]})"
    if len(p.split()) > LONG_PROMPT_WORDS:
        return 2, "long, detailed request"
    for pattern in TIER0_PATTERNS:
        if re.search(pattern, p):
            return 0, "direct git/GitHub action"
    return 1, "retrieval or summary"


def model_chain(tier: int, api_keys: Dict[str, str]) -> List[str]:
    """Models with a saved key, best for `tier` first, then the other tier."""
    available = [m for m in TIER_CANDIDATES[1] + TIER_CANDIDATES[2] if is_available(m, api_keys)]
    first = [m for m in available if MODEL_CATALOG[m]["tier"] == (2 if tier == 2 else 1)]
    return first + [m for m in available if m not in first]


def route(prompt: str, api_keys: Dict[str, str], requested: str = "auto") -> RouteDecision:
    """Pick the model for this message."""
    if requested and requested != "auto":
        if requested == SMART_AGENT:
            return RouteDecision(0, SMART_AGENT, "selected manually", [SMART_AGENT], requested)
        if is_available(requested, api_keys):
            tier = model_info(requested).get("tier", 1)
            return RouteDecision(tier, requested, "selected manually", [requested, SMART_AGENT], requested)
        # Fall through to auto routing when the chosen model has no key.
        decision = route(prompt, api_keys)
        decision.reason = f"{model_info(requested).get('label', requested)} has no saved key, auto-routed: {decision.reason}"
        decision.requested = requested
        return decision

    tier, reason = classify(prompt)
    if tier == 0:
        return RouteDecision(0, SMART_AGENT, reason, [SMART_AGENT])

    chain = model_chain(tier, api_keys)
    if not chain:
        return RouteDecision(0, SMART_AGENT, f"{reason}; no API keys saved, using the free local agent", [SMART_AGENT])

    chosen = chain[0]
    actual_tier = MODEL_CATALOG[chosen]["tier"]
    if actual_tier != tier:
        reason += f"; no Tier {tier} key saved, using Tier {actual_tier}"
    return RouteDecision(actual_tier, chosen, reason, chain + [SMART_AGENT])


def tool_specs() -> List[Dict[str, Any]]:
    """MCP tools as provider-neutral JSON-schema function specs."""
    specs = []
    for name, meta in TOOL_REGISTRY.items():
        props, required = {}, []
        for p_name, p in meta.get("params", {}).items():
            props[p_name] = {"type": p.get("type", "string"), "description": p.get("desc", "")}
            if p.get("required"):
                required.append(p_name)
        specs.append({
            "name": name,
            "description": meta.get("desc", ""),
            "parameters": {"type": "object", "properties": props, "required": required},
        })
    return specs


def clean_history(history: Optional[List[Dict[str, Any]]]) -> List[Dict[str, str]]:
    """Last few text turns, alternating and starting with the user."""
    msgs = [
        {"role": m.get("role"), "content": str(m.get("content") or "")[:MAX_HISTORY_CHARS]}
        for m in (history or [])
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ][-MAX_HISTORY_MESSAGES:]
    out: List[Dict[str, str]] = []
    for m in msgs:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = m  # keep the latest of consecutive same-role turns
        else:
            out.append(m)
    while out and out[0]["role"] != "user":
        out.pop(0)
    if out and out[-1]["role"] == "user":
        out.pop()  # the new prompt is added separately
    return out


def _for_model(result: Dict[str, Any]) -> Dict[str, Any]:
    """Keep huge tool payloads (e.g. diffs) from flooding the model's context."""
    text = json.dumps(result, default=str)
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return result
    return {
        "ok": result.get("ok"),
        "error": result.get("error"),
        "truncated": True,
        "data_preview": text[:MAX_TOOL_RESULT_CHARS],
    }


Emit = Optional[Callable[[Dict[str, Any]], None]]


def _emit(on_event: Emit, **event: Any) -> None:
    if on_event:
        on_event(event)


async def run_model(model_id: str, prompt: str, api_keys: Dict[str, str],
                    history: List[Dict[str, str]], on_event: Emit = None) -> Dict[str, Any]:
    """Let the model call tools for up to MAX_TOOL_ROUNDS rounds, then answer."""
    session = make_session(model_id, api_keys, SYSTEM_PROMPT, tool_specs())
    session.add_history(history)
    session.add_user(prompt)

    usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}

    def count(turn):
        usage["prompt_tokens"] += turn.prompt_tokens
        usage["completion_tokens"] += turn.completion_tokens
        usage["llm_calls"] += 1

    turn = await session.step()
    count(turn)
    tool_calls: List[Dict[str, Any]] = []
    rounds = 0

    # Each round: run the tools the model asked for, show it the results, and
    # let it either ask for more (e.g. clone, then list branches) or answer.
    while turn.tool_calls and rounds < MAX_TOOL_ROUNDS:
        rounds += 1
        results = []
        for call in turn.tool_calls:
            _emit(on_event, type="tool_start", name=call.name, arguments=call.arguments)
            result = await asyncio.to_thread(mcp_manager.execute_tool, call.name, call.arguments)
            _emit(on_event, type="tool_end", name=call.name, ok=result.get("ok", True),
                  ms=result.get("execution_ms"))
            tool_calls.append({"name": call.name, "arguments": call.arguments, "result": result})
            results.append(ToolResult(call, _for_model(result), is_error=not result.get("ok", True)))
        session.add_tool_results(results)
        _emit(on_event, type="thinking")
        turn = await session.step(allow_tools=rounds < MAX_TOOL_ROUNDS)
        count(turn)

    return {"content": turn.text.strip(), "tool_calls": tool_calls, "usage": usage, "tool_rounds": rounds}


# Words that start a new step in "do X and then Y" requests.
STEP_VERBS = ("clone", "pull", "list", "show", "get", "check", "compare", "diff", "find",
              "search", "summarize", "summarise", "switch", "checkout", "give")
STEP_SPLIT = re.compile(r"\s*(?:;|,?\s+(?:and then|then|after that|and also)\s+)", re.I)
REPO_RE = re.compile(r"\b([\w.-]+/[\w.-]+)\b")


QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")


def protect_quotes(text: str) -> tuple[str, List[str]]:
    """Hide quoted text ('a;b', "x and y") so splitting can't cut through it."""
    saved: List[str] = []

    def keep(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    return QUOTED_RE.sub(keep, text), saved


def restore_quotes(text: str, saved: List[str]) -> str:
    # Placeholders this call didn't make (from an outer call) are left alone.
    return re.sub(r"\x00(\d+)\x00",
                  lambda m: saved[int(m.group(1))] if int(m.group(1)) < len(saved) else m.group(0), text)


def split_steps(prompt: str, limit: int = MAX_TOOL_ROUNDS) -> List[str]:
    """'clone a/b and list its branches' -> ['clone a/b', 'list its branches a/b']."""
    text, saved = protect_quotes(prompt.strip())
    parts: List[str] = []
    for chunk in STEP_SPLIT.split(text):
        # A plain "and" only starts a new step when an action verb follows it.
        pieces = re.split(r"\s+and\s+(?=(?:%s)\b)" % "|".join(STEP_VERBS), chunk, flags=re.I)
        pieces = [p.strip(" ,.") for p in pieces if p.strip(" ,.")]
        if len(pieces) > 1 and len(pieces[0].split()) == 1:
            pieces[:2] = [f"{pieces[0]} and {pieces[1]}"]  # "create and switch to X" is one step
        parts.extend(pieces)
    parts = [restore_quotes(p, saved) for p in parts]
    if len(parts) <= 1:
        return [prompt]

    repo = None
    steps = []
    for part in parts[:limit]:
        found = REPO_RE.search(part)
        if found:
            repo = found.group(1)
        elif repo:
            part = f"{part} {repo}"  # "list its branches" -> about the same repo
        steps.append(part)
    return steps


async def run_smart_agent(prompt: str, on_event: Emit = None,
                          history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Tier 0, no paid model: the recursive harness with local tools only.

    Splits the request into steps, picks each step's tool with the trained
    model (keyword rules as fallback) and repairs failed calls (harness.py).
    """
    out = await harness.run(prompt, {}, on_event, use_models=False, history=history)
    return {"content": out["content"], "tool_calls": out["tool_calls"], "usage": None,
            "harness": out["harness"]}


async def answer(prompt: str, api_keys: Dict[str, str], requested: str = "auto",
                 history: Optional[List[Dict[str, Any]]] = None, on_event: Emit = None) -> Dict[str, Any]:
    """Route the message, run it, and fall back down the chain on failure.

    on_event (optional) is called with progress updates as they happen:
    route chosen, model tried, tool started/finished, fallback.
    """
    original = prompt
    prompt = pick_option(prompt, history) or join_clarification(prompt, history)

    # "use the smart agent to ...", "ask Claude: ...", "from now on use Gemini"
    directive = directives.parse(prompt)
    asked_for = None
    if directive:
        if directive.only_instruction:
            return acknowledge(directive, api_keys, original)
        prompt = directive.cleaned
        if directive.target == directives.AUTO:
            requested = "auto"
        else:
            requested = asked_for = directives.resolve(directive.target, classify(prompt)[0], api_keys)
    # "use the smart agent for the same task", "do that again"
    prompt = refer_back(prompt, history)

    decision = route(prompt, api_keys, requested)
    if asked_for:
        decision.reason = f"you asked for {model_info(asked_for).get('label', asked_for)}" + (
            "" if decision.model == asked_for else f"; {decision.reason}")
    hist = clean_history(history)
    attempts: List[Dict[str, str]] = []
    _emit(on_event, type="route", tier=decision.tier, model=decision.model,
          label=model_info(decision.model).get("label", decision.model), reason=decision.reason)

    def finish(out: Dict[str, Any], model_id: str, start: float) -> Dict[str, Any]:
        out["model"] = model_id
        out["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        out["route"] = decision.as_dict()
        out["route"]["used_model"] = model_id
        out["route"]["used_tier"] = model_info(model_id).get("tier", 0)
        if directive:
            out["route"]["directive"] = {"model": requested, "sticky": directive.sticky,
                                         "label": model_info(requested).get("label", requested)}
        out["fallbacks"] = attempts
        note = substitution_note(requested, model_id, api_keys, attempts)
        if note:
            out["content"] = f"{note}\n\n{out['content']}"
        return out

    # Auto mode: Tier 0 actions and multi-step requests go through the
    # recursive harness, which routes each step on its own (harness.py).
    if decision.requested in ("auto", "", None) and decision.model != SMART_AGENT \
            and harness.should_use(prompt, decision.tier):
        start = time.perf_counter()
        out = await harness.run(prompt, api_keys, on_event, history=history)
        if out["content"]:
            return finish(out, out["answer_model"], start)

    for model_id in decision.candidates:
        start = time.perf_counter()
        _emit(on_event, type="model", model=model_id, label=model_info(model_id).get("label", model_id))
        if model_id == SMART_AGENT:
            out = await run_smart_agent(prompt, on_event, history)
        else:
            try:
                out = await run_model(model_id, prompt, api_keys, hist, on_event)
            except ProviderError as e:
                attempts.append({"model": model_id, "error": str(e)})
                _emit(on_event, type="fallback", model=model_id, error=str(e))
                continue
            if not out["content"] and not out["tool_calls"]:
                attempts.append({"model": model_id, "error": "empty response"})
                _emit(on_event, type="fallback", model=model_id, error="empty response")
                continue
        return finish(out, model_id, start)

    raise RuntimeError("no route produced an answer")  # unreachable: smart agent always answers


# ---------------------------------------------------------------- talking with the user
def _last_exchange(prompt: str, history: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    msgs = [m for m in (history or []) if m.get("role") in ("user", "assistant")]
    if msgs and msgs[-1].get("role") == "user" and str(msgs[-1].get("content") or "").strip() == prompt.strip():
        msgs = msgs[:-1]  # the history may already end with this message
    return msgs


def pick_option(prompt: str, history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    """"2" after a "Did you mean: 1. ... 2. ..." reply becomes option 2's request."""
    from .smart_agent import picked_option
    msgs = _last_exchange(prompt, history)
    if not msgs or msgs[-1].get("role") != "assistant":
        return None
    return picked_option(prompt, str(msgs[-1].get("content") or ""))


def join_clarification(prompt: str, history: Optional[List[Dict[str, Any]]]) -> str:
    """If the last reply asked for a detail, join the user's answer to their request.

    "show the last 5 commits" -> "Which repository?" -> "pallets/flask"
    becomes "show the last 5 commits pallets/flask".
    """
    msgs = _last_exchange(prompt, history)
    if len(msgs) < 2 or msgs[-1].get("role") != "assistant" or msgs[-2].get("role") != "user":
        return prompt
    from .smart_agent import CLARIFY_PREFIX
    if not str(msgs[-1].get("content") or "").startswith(CLARIFY_PREFIX) or len(prompt.split()) > 8:
        return prompt
    answer = re.sub(r"^(it'?s|use|the|in|on|of|for)\s+", "", prompt.strip(" .!"), flags=re.I)
    return f"{str(msgs[-2]['content']).strip()} {answer}"


SAME_TASK = re.compile(
    r"^(?:(?:please|now|ok(?:ay)?|and)\s+)*(?:(?:do|run|redo|repeat|try|answer|for)\s+)?"
    r"(?:it|this|that|the same|same|the (?:same |previous |last |above )?(?:task|thing|one|question|request|search|query|prompt)"
    r"|the same (?:task|thing|one|question|request|search|query|prompt)|same (?:task|thing|one|question|request|search|query|prompt))"
    r"(?:\s+(?:again|too|as well|as before|please))*\s*[.!?]*$", re.I)


def refer_back(prompt: str, history: Optional[List[Dict[str, Any]]]) -> str:
    """Replace "the same task" / "do that again" with the user's previous request."""
    if not SAME_TASK.match(prompt.strip()):
        return prompt
    users = [str(m.get("content") or "").strip() for m in (history or []) if m.get("role") == "user"]
    if users and users[-1] == prompt.strip():
        users = users[:-1]
    for earlier in reversed(users):
        d = directives.parse(earlier)
        text = d.cleaned if d else earlier
        if text and not SAME_TASK.match(text) and not (d and d.only_instruction):
            return text
    return prompt


def acknowledge(directive: "directives.Directive", api_keys: Dict[str, str], original: str) -> Dict[str, Any]:
    """Reply to a message that only says who should answer ("use opus from now on")."""
    if directive.target == directives.AUTO:
        model, text = "auto", "Okay, I'll pick the model for each message automatically again."
    else:
        model = directives.resolve(directive.target, 1, api_keys)
        label = model_info(model).get("label", model)
        when = "from now on" if directive.sticky else "for your next message"
        if model == SMART_AGENT:
            text = (f"Okay, I'll use the free **Smart Agent** {when}. It runs repository tools on your "
                    "computer without any AI model, so it can't hold a general conversation.")
        elif is_available(model, api_keys):
            text = f"Okay, I'll use **{label}** {when}."
            if directive.target.startswith("@") and MODEL_CATALOG[model]["tier"] == 1:
                text += " That's the quick one; for a hard question, ask for the stronger model by name."
        else:
            what = {"anthropic": "Anthropic API key", "openai": "OpenAI API key", "gemini": "Gemini API key",
                    "groq": "Groq API key", "ollama": "Ollama address"}[MODEL_CATALOG[model]["provider"]]
            text = (f"Okay, I'll use **{label}** {when}, but there's no {what} saved yet. Add it in "
                    "**Settings**; until then I'll answer with the best model you have.")
    decision = RouteDecision(0, SMART_AGENT, "instruction only", [SMART_AGENT], model)
    out = decision.as_dict()
    out.update(used_model=SMART_AGENT, used_tier=0,
               directive={"model": model, "sticky": directive.sticky or model == "auto",
                          "label": model_info(model).get("label", model)})
    return {"content": text, "tool_calls": [], "usage": None, "model": SMART_AGENT,
            "latency_ms": 0.0, "route": out, "fallbacks": []}


def substitution_note(requested: str, used: str, api_keys: Dict[str, str],
                      attempts: List[Dict[str, str]]) -> Optional[str]:
    """Tell the user when the model they asked for didn't answer, and why."""
    if not requested or requested in ("auto", used):
        return None
    asked = model_info(requested).get("label", requested)
    got = model_info(used).get("label", used)
    failed = next((a for a in attempts if a["model"] == requested), None)
    if failed:
        why = f"{asked} didn't answer ({failed['error'][:120]})"
    elif requested != SMART_AGENT and not is_available(requested, api_keys):
        why = f"there's no key saved for {asked} (add one in Settings)"
    else:
        return None
    return f"_You asked for {asked}, but {why}, so {got} answered._"
