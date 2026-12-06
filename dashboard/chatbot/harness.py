"""
Recursive harness: split a request into steps, route every step on its own,
and repair failed tool calls.

The plain router (router.py) sends a whole message to one model and lets it
call tools. The harness does three things on top of that:

1. Recursive decomposition. "Compare a/b and c/d: which has more stars and
   open issues?" becomes one step per repository; "is it worth contributing
   to a/b? check activity and issues" becomes a judgement plus one step per
   thing to check. Each piece is split again until it is a single action or
   MAX_DEPTH is reached.

2. Per-step routing with the trained model. For every step the intent model
   (intent.py) predicts the tool and the tier. If it is confident and the
   arguments can be read from the text (slots.py), the tool runs locally for
   free. Only steps it can't handle go to a paid model, and that model is
   picked for the step's own tier, so an easy step never pays for a strong
   model. A paid model is also used once at the end to write the answer, if
   the request needs reasoning and a key is saved.

3. Self-healing. When a tool fails, the error is matched against known
   failures and the call is repaired and retried (at most MAX_REPAIRS times):
     - repository folder missing    -> clone the repository, retry
     - branch/ref unknown           -> list branches, use the closest name, retry
     - timeout / rate limit         -> retry once
   Safety errors (path outside the workspace, invalid names) are never
   "repaired": they are reported as they are.

Limits keep it bounded: MAX_DEPTH levels of splitting, MAX_STEPS steps and
MAX_TOOL_CALLS tool calls per request. Step results are shortened before a
model sees them (context compaction).
"""

from __future__ import annotations

import asyncio
import difflib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..mcp_tools.registry import TOOL_REGISTRY
from ..mcp_tools.runner import mcp_manager
from ..usage import token_tracker
from . import intent, router, slots
from .models import SMART_AGENT, model_info
from .providers import ProviderError
from .smart_agent import (CLARIFY_PREFIX, UNSUPPORTED_REPLY, BuiltInSmartAgent, chat_reply,
                          is_small_talk, suggest)

MAX_DEPTH = 2
MAX_STEPS = 6
MAX_TOOL_CALLS = 10
MAX_REPAIRS = 2
STEP_RESULT_CHARS = 3000

Emit = Optional[Callable[[Dict[str, Any]], None]]
Executor = Callable[[str, Dict[str, Any]], Dict[str, Any]]

REPO_RE = re.compile(r"(?<![\w./-])[A-Za-z0-9][\w.-]*/[\w.-]+(?![\w/])")
QUESTION_WORDS = r"(?:is|are|was|were|what|which|how|who|any|does|do|did|has|have|can|should|when|where)"
ACTION_VERBS = r"(?:check|show|get|list|look at|give me|find|tell me)"
CONJ = r"(?:and|or|vs\.?|versus|with)"


# ------------------------------------------------------------------ splitting
def _repos(text: str) -> List[str]:
    found = []
    for m in REPO_RE.finditer(text):
        r = m.group(0).rstrip(".,;:?!")
        if r.lower() in slots.SLASH_WORDS or slots.FILE_EXT_RE.search(r) or r in found:
            continue
        if r.split("/")[0] in ("origin", "upstream", "remotes", "refs", "heads"):
            continue  # a remote branch such as origin/test, not a repository
        found.append(r)
    return found


def _split_once(text: str) -> List[str]:
    """One level of splitting; returns [text] when there's nothing to split."""
    text, saved = router.protect_quotes(text.strip())
    return [router.restore_quotes(p, saved) for p in _split_protected(text)]


def _split_protected(text: str) -> List[str]:

    # 1. Several sentences: "Is it worth contributing to a/b? Check activity and issues."
    sentences = [s.strip() for s in re.split(r"(?<=[?.!])\s+(?=[A-Z])", text) if s.strip()]
    if len(sentences) > 1:
        return sentences

    # 2. Several repositories and no explicit sequence: one step per repository,
    #    same question ("compare a/b and c/d: which has more stars?").
    repos = _repos(text)
    if len(repos) > 1 and not re.search(r"\b(then|after that)\b|;", text, re.I):
        pieces = []
        for keep in repos:
            piece = text
            for other in repos:
                if other != keep:
                    # drop the other repository and one "and"/"or"/"vs" next to it
                    piece = re.sub(rf"(\s+{CONJ})?\s*{re.escape(other)}(\s+{CONJ}\b)?", "", piece, count=1)
            piece = re.sub(r"\s{2,}", " ", piece).replace(" :", ":").replace(" ,", ",").strip(" ,")
            pieces.append(piece)
        return pieces

    # 3. Explicit sequence: "clone a/b and then list its branches" (router.split_steps)
    steps = router.split_steps(text, limit=MAX_STEPS)
    if len(steps) > 1:
        return steps

    # 4. Two questions in one: "which branch am I on, and is anything uncommitted?"
    parts = re.split(rf",?\s+and\s+(?={QUESTION_WORDS}\b)", text, flags=re.I)
    if len(parts) > 1:
        return [p.strip(" ,") for p in parts]

    # 5. A list of things to look at: "check activity, issues and contributors"
    # Only plain nouns are split: "diff between master and dev" is one thing.
    m = re.match(rf"^({ACTION_VERBS})\s+(?:the\s+)?(.+?)[.?!]?$", text, re.I)
    if m and not re.search(r"\b(between|of|in|on|from|to|with|against|vs)\b|/|__", m.group(2), re.I):
        items = [i.strip() for i in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(2)) if i.strip()]
        if 1 < len(items) <= 4 and all(len(i.split()) <= 3 for i in items):
            return [f"{m.group(1)} {i}" for i in items]
    return [text]


def decompose(text: str, depth: int = 0) -> List[Tuple[str, int]]:
    """Split recursively; returns (step text, depth) pairs, at most MAX_STEPS."""
    pieces = _split_once(text) if depth < MAX_DEPTH else [text]
    if len(pieces) <= 1:
        return [(text.strip(), depth)]
    out: List[Tuple[str, int]] = []
    for piece in pieces:
        out.extend(decompose(piece, depth + 1))
    return out[:MAX_STEPS]


# ------------------------------------------------------------------ repairs
SAFETY_ERRORS = re.compile(
    r"must be inside workspace|escapes the repo|invalid characters|owner/repo' format|"
    r"blocked|not allowed|permission|unknown tool", re.I)
MISSING_REPO = re.compile(r"not found|no such file|does not exist|cannot find|not a git repository", re.I)
UNKNOWN_REF = re.compile(r"unknown revision|did not match any|invalid reference|bad revision|"
                         r"not a valid (object|ref)|ambiguous argument|pathspec", re.I)
TRANSIENT = re.compile(r"timed? ?out|rate limit|temporar|try again|50[23]", re.I)
BRANCH_ARGS = {"checkout_branch": ["branch"], "get_diff": ["base", "head"], "compare_branches": ["branch_a", "branch_b"]}


def _closest_branch(name: str, branches: List[str]) -> Optional[str]:
    names = []
    for b in branches:
        b = b.replace("remotes/", "").split(" -> ")[0].strip()
        names.append(b)
        if b.startswith("origin/"):
            names.append(b[len("origin/"):])
    names = list(dict.fromkeys(names))
    swap = {"main": "master", "master": "main"}.get(name)
    if swap in names:
        return swap
    for cand in (f"origin/{name}",):
        if cand in names:
            return cand
    close = difflib.get_close_matches(name, names, n=1, cutoff=0.6)
    return close[0] if close and close[0] != name else None


# ------------------------------------------------------------------ the harness
@dataclass
class Step:
    text: str
    depth: int
    how: str = ""                 # "local", "model", "blocked", "chat", "ask"
    tool: Optional[str] = None
    args: Dict[str, Any] = field(default_factory=dict)
    tier: int = 0
    confidence: Optional[float] = None
    source: str = ""              # "trained model", "keyword rules", model id
    ok: bool = True
    reply: str = ""
    repairs: List[str] = field(default_factory=list)
    result: Any = None

    def summary(self) -> Dict[str, Any]:
        return {"text": self.text, "depth": self.depth, "how": self.how, "tool": self.tool,
                "args": self.args, "tier": self.tier, "ok": self.ok, "source": self.source,
                "confidence": None if self.confidence is None else round(self.confidence, 3),
                "repairs": self.repairs}


class Harness:
    def __init__(self, api_keys: Dict[str, str], on_event: Emit = None,
                 execute: Optional[Executor] = None, use_models: bool = True):
        self.api_keys = api_keys or {}
        self.on_event = on_event
        self.execute = execute or mcp_manager.execute_tool
        self.use_models = use_models
        self.tool_calls: List[Dict[str, Any]] = []
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0, "cost_usd": 0.0, "by_model": {}}
        self.context: Dict[str, Any] = {}
        self.answer_model: Optional[str] = None

    # -------------------------------------------------------------- helpers
    def emit(self, **event: Any) -> None:
        if self.on_event:
            self.on_event(event)

    def chain(self, tier: int) -> List[str]:
        return router.model_chain(tier, self.api_keys) if self.use_models else []

    def add_usage(self, model_id: str, usage: Dict[str, Any]) -> None:
        p, c = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        u = self.usage
        u["prompt_tokens"] += p
        u["completion_tokens"] += c
        u["llm_calls"] += usage.get("llm_calls", 1)
        cost = token_tracker.calculate_cost(model_id, p, c)
        u["cost_usd"] = round(u["cost_usd"] + cost, 6)
        m = u["by_model"].setdefault(model_id, {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})
        m["prompt_tokens"] += p
        m["completion_tokens"] += c
        m["cost_usd"] = round(m["cost_usd"] + cost, 6)

    async def call_tool(self, tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if len(self.tool_calls) >= MAX_TOOL_CALLS:
            return {"ok": False, "error": f"tool budget used up ({MAX_TOOL_CALLS} calls)"}
        self.emit(type="tool_start", name=tool, arguments=args)
        result = await asyncio.to_thread(self.execute, tool, args)
        self.emit(type="tool_end", name=tool, ok=result.get("ok", True), ms=result.get("execution_ms"))
        self.tool_calls.append({"name": tool, "arguments": args, "result": result})
        return result

    def remember(self, tool: str, args: Dict[str, Any], result: Dict[str, Any]) -> None:
        """Carry the repository forward so later steps ("its branches") know it."""
        repo = args.get("owner_repo")
        if not repo and args.get("repo_path") and "__" in str(args["repo_path"]):
            repo = str(args["repo_path"]).replace("__", "/", 1)
        if repo and "/" in repo:
            self.context["last_repo"] = repo
        if tool == "clone_repo" and result.get("ok"):
            path = (result.get("data") or {}).get("repo_path", "")
            folder = str(path).rstrip("/").split("/")[-1]
            if folder:
                self.context.setdefault("cloned", [])
                if folder not in self.context["cloned"]:
                    self.context["cloned"].append(folder)

    # -------------------------------------------------------------- repairs
    async def repair(self, step: Step, result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """New arguments to retry with (after any fixing calls), or None."""
        error = str(result.get("error") or "")
        data = result.get("data") or {}
        if isinstance(data, dict) and data.get("success") is False:
            error = error or str(data.get("message") or "")
        if not error or SAFETY_ERRORS.search(error):
            return None
        tool, args = step.tool, step.args

        if TRANSIENT.search(error) and "transient" not in step.repairs:
            step.repairs.append("transient")
            self.emit(type="repair", step=step.text, action="retrying after a temporary error")
            return dict(args)

        if tool in BRANCH_ARGS and UNKNOWN_REF.search(error) and args.get("repo_path"):
            listing = await self.call_tool("list_branches", {"repo_path": args["repo_path"]})
            branches = (listing.get("data") or {}).get("branches") or []
            new_args = dict(args)
            changed = []
            for key in BRANCH_ARGS[tool]:
                name = args.get(key)
                if name and not any(name == b.replace("remotes/", "") or b.endswith("/" + name) or b == name
                                    for b in branches):
                    fix = _closest_branch(name, branches)
                    if fix:
                        new_args[key] = fix
                        changed.append(f"{name} -> {fix}")
            if changed:
                step.repairs.append("branch: " + ", ".join(changed))
                self.emit(type="repair", step=step.text, action="using branch " + ", ".join(changed))
                return new_args
            return None

        path = str(args.get("repo_path") or "")
        if MISSING_REPO.search(error) and "__" in path and "clone" not in step.repairs:
            owner_repo = path.replace("__", "/", 1)
            step.repairs.append("clone")
            self.emit(type="repair", step=step.text, action=f"{path} isn't cloned yet, cloning {owner_repo}")
            cloned = await self.call_tool("clone_repo", {"owner_repo": owner_repo})
            self.remember("clone_repo", {"owner_repo": owner_repo}, cloned)
            return dict(args) if cloned.get("ok") else None
        return None

    def failed(self, result: Dict[str, Any]) -> bool:
        data = result.get("data")
        return not result.get("ok", True) or (isinstance(data, dict) and data.get("success") is False)

    # -------------------------------------------------------------- one step
    async def run_local(self, step: Step) -> None:
        result = await self.call_tool(step.tool, step.args)
        while self.failed(result) and len(step.repairs) < MAX_REPAIRS:
            new_args = await self.repair(step, result)
            if new_args is None:
                break
            step.args = new_args
            result = await self.call_tool(step.tool, step.args)
        step.ok = not self.failed(result)
        step.result = result
        step.reply = BuiltInSmartAgent.respond(step.tool, step.args, result)
        self.remember(step.tool, step.args, result)

    async def run_with_model(self, step: Step) -> bool:
        """Hand one step to a paid model chosen for this step's tier."""
        repo = self.context.get("last_repo")
        prompt = step.text + (f"\n\n(Repository: {repo}; workspace folder: {repo.replace('/', '__')})" if repo else "")
        for model_id in self.chain(step.tier):
            self.emit(type="model", model=model_id, label=model_info(model_id).get("label", model_id), step=step.text)
            try:
                out = await router.run_model(model_id, prompt, self.api_keys, [], self.on_event)
            except ProviderError as e:
                self.emit(type="fallback", model=model_id, error=str(e))
                continue
            self.add_usage(model_id, out["usage"])
            self.tool_calls.extend(out["tool_calls"])
            for call in out["tool_calls"]:
                self.remember(call["name"], call["arguments"], call["result"])
            step.how, step.source, step.reply = "model", model_id, out["content"]
            step.ok = bool(out["content"])
            step.result = [c["result"] for c in out["tool_calls"]]
            return True
        return False

    async def run_step(self, step: Step) -> None:
        pred = intent.predict(step.text)
        if pred:
            step.tier, step.confidence = pred.tier, pred.tool_conf
        context = {**self.context, "cloned": self.context.get("cloned", [])}

        if pred and pred.confident and pred.tool == intent.NO_TOOL:
            step.how, step.source, step.ok, step.reply = "blocked", "trained model", True, UNSUPPORTED_REPLY
            return
        small_talk = is_small_talk(step.text) and (not pred or pred.tool_conf < 0.6)
        if small_talk or (pred and pred.confident and pred.tool == intent.CHAT):
            step.how, step.source = "chat", "trained model"
            if not await self.run_with_model(step):
                step.reply = chat_reply(step.text)
            return

        missing: List[str] = []
        if pred and pred.confident:
            args, missing = slots.extract_args(pred.tool, step.text, context)
            if not missing:
                step.how, step.tool, step.args, step.source = "local", pred.tool, args, "trained model"
                await self.run_local(step)
                return

        # The trained model is unsure or an argument is missing: a paid model
        # for this step's tier if there is one.
        if await self.run_with_model(step):
            return
        # No model: ask the user rather than guess a repository.
        if missing:
            self.ask(step, pred.tool, missing, context)
            return
        tool, args = BuiltInSmartAgent.plan_keywords(step.text)
        # Unsure, and the keyword rules don't back up the model's best guess:
        # offer the likeliest readings instead of running a guess.
        if pred and not pred.confident and tool != pred.tool:
            choices = suggest(pred, step.text, context)
            if choices:
                step.how, step.ok, step.source, step.reply = "ask", False, "unsure", choices
                return
        guessed = [k for k in ("owner_repo", "repo_path") if k in args and not slots.derivable(k, step.text, context)]
        if guessed:
            self.ask(step, tool, guessed, context)
            return
        step.how, step.tool, step.args, step.source = "local", tool, args, "keyword rules"
        await self.run_local(step)

    def ask(self, step: Step, tool: str, missing: List[str], context: Dict[str, Any]) -> None:
        step.how, step.tool, step.ok, step.source = "ask", tool, False, "needs a detail"
        step.reply = f"{CLARIFY_PREFIX} {slots.question(tool, missing, context)}"

    # -------------------------------------------------------------- the answer
    async def synthesize(self, prompt: str, steps: List[Step], tier: int) -> Optional[str]:
        """One model call that writes the final answer from the step results."""
        used = sorted({c["name"] for c in self.tool_calls if c["name"] in TOOL_REGISTRY}) or ["get_repo_info"]
        specs = [s for s in router.tool_specs() if s["name"] in used]
        evidence = []
        for i, s in enumerate(steps, 1):
            if s.how == "model":
                body = s.reply
            elif isinstance(s.result, dict):
                body = json.dumps(router._for_model(s.result), default=str)[:STEP_RESULT_CHARS]
            else:
                body = s.reply
            evidence.append(f"Step {i}: {s.text}\nTool: {s.tool or '-'} {json.dumps(s.args)}\nResult: {body}")
        message = (f"{prompt}\n\nThese steps were already run for this request:\n\n" + "\n\n".join(evidence)
                   + "\n\nAnswer the request from these results. Don't call tools.")
        for model_id in self.chain(tier):
            self.emit(type="model", model=model_id, label=model_info(model_id).get("label", model_id))
            try:
                session = router.make_session(model_id, self.api_keys, router.SYSTEM_PROMPT, specs)
                session.add_user(message)
                turn = await session.step(allow_tools=False)
            except ProviderError as e:
                self.emit(type="fallback", model=model_id, error=str(e))
                continue
            self.add_usage(model_id, {"prompt_tokens": turn.prompt_tokens,
                                      "completion_tokens": turn.completion_tokens, "llm_calls": 1})
            if turn.text.strip():
                self.answer_model = model_id
                return turn.text.strip()
        return None

    async def run(self, prompt: str, history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        start = time.perf_counter()
        self.context["cloned"] = list(mcp_manager.get_status().get("cloned_repos", []))
        repo = repo_from_history(history)
        if repo:
            self.context["last_repo"] = repo
        pieces = decompose(prompt)
        steps = [Step(text, depth) for text, depth in pieces]
        overall_tier, reason = router.classify(prompt)
        self.emit(type="plan", steps=[s.text for s in steps], tier=overall_tier)

        for i, step in enumerate(steps, 1):
            self.emit(type="step", index=i, total=len(steps), text=step.text)
            await self.run_step(step)
            if step.how == "ask":
                steps = steps[:i]  # wait for the user's answer before going on
                break

        content = None
        if steps[-1].how == "ask":
            done = [s for s in steps[:-1] if s.reply]
            content = "\n\n".join([s.reply for s in done] + [steps[-1].reply])
        needs_reasoning = overall_tier >= 1 and (len(steps) > 1 or overall_tier == 2)
        if content is None and needs_reasoning and any(s.how != "blocked" for s in steps):
            content = await self.synthesize(prompt, steps, overall_tier)
        if content is None:
            if len(steps) == 1:
                content = steps[0].reply
            else:
                content = "\n\n".join(f"**Step {i}: {s.text}**\n\n{s.reply}" for i, s in enumerate(steps, 1))
                if needs_reasoning and not self.chain(overall_tier):
                    content += "\n\n_Add an API key in Settings to get a written comparison or recommendation._"

        used_models = list(self.usage["by_model"])
        return {
            "content": content,
            "tool_calls": self.tool_calls,
            "usage": dict(self.usage) if self.usage["llm_calls"] else None,
            "answer_model": self.answer_model or (used_models[-1] if used_models else SMART_AGENT),
            "harness": {
                "steps": [s.summary() for s in steps],
                "depth": max(s.depth for s in steps),
                "repairs": sum(len(s.repairs) for s in steps),
                "local_steps": sum(1 for s in steps if s.how == "local"),
                "model_steps": sum(1 for s in steps if s.how == "model"),
                "tier": overall_tier,
                "tier_reason": reason,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            },
        }


def repo_from_history(history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    """The repository the user talked about most recently ("its branches" then means it)."""
    for m in reversed(history or []):
        if m.get("role") != "user":
            continue
        text = str(m.get("content") or "")
        repo = slots.find_owner_repo(text)
        if repo and "/" in repo and not re.search(r"[;\s]", repo):
            return repo
    return None


def should_use(prompt: str, tier: int) -> bool:
    """Use the harness for multi-step requests and for Tier 0 actions."""
    return tier == 0 or len(decompose(prompt)) > 1


async def run(prompt: str, api_keys: Dict[str, str], on_event: Emit = None,
              execute: Optional[Executor] = None, use_models: bool = True,
              history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return await Harness(api_keys, on_event, execute, use_models).run(prompt, history)


def run_sync(prompt: str, **kw: Any) -> Dict[str, Any]:
    return asyncio.run(run(prompt, kw.pop("api_keys", {}), **kw))
