"""Adaptive router and chatbot engine, with model calls faked (no network)."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from dashboard import server
from dashboard.chatbot import engine, router
from dashboard.chatbot.providers import ProviderError, ToolCall, Turn
from dashboard.usage import token_tracker


# ---------- classification ----------

@pytest.mark.parametrize("prompt,tier", [
    ("clone octocat/Hello-World", 0),
    ("list branches in acme__demo", 0),
    ("show the last 5 commits", 0),
    ("git status for acme__demo", 0),
    ("summarize facebook/react", 1),
    ("search for mcp servers", 1),
    ("who are the top contributors of django/django", 1),
    ("why does the build fail on dev?", 2),
    ("audit vercel/next.js for security issues", 2),
    ("compare main and dev in acme__demo", 2),
    ("please " + "explain this repository in detail " * 10, 2),
])
def test_classify_rules(prompt, tier):
    assert router.classify_rules(prompt)[0] == tier


@pytest.mark.parametrize("prompt,tier", [
    ("clone octocat/Hello-World", 0),
    ("list branches in acme__demo", 0),
    ("summarize facebook/react", 1),
    ("search for mcp servers", 1),
    ("hello there", 1),
    ("why does the build fail on dev?", 2),
    ("review PR #12 on acme/demo and tell me if it is safe to merge", 2),
    ("please " + "explain this repository in detail " * 10, 2),
])
def test_classify_with_trained_model(prompt, tier):
    tier_found, reason = router.classify(prompt)
    assert tier_found == tier, reason


def test_classify_falls_back_to_rules_without_model(monkeypatch):
    monkeypatch.setattr(router.intent, "predict", lambda p: None)
    assert router.classify("compare main and dev in acme__demo") == router.classify_rules("compare main and dev in acme__demo")


# ---------- model selection ----------

def test_no_keys_always_local():
    for p in ["summarize a/b", "why does x fail", "clone a/b"]:
        d = router.route(p, {})
        assert d.model == "smart-agent" and d.candidates == ["smart-agent"]


def test_tier1_prefers_fast_models_in_doc_order():
    assert router.route("summarize a/b", {"anthropic": "k", "openai": "k"}).model == "gpt-6-luna"
    assert router.route("summarize a/b", {"groq": "k", "openai": "k"}).model == "gpt-oss-120b"
    assert router.route("summarize a/b", {"anthropic": "k"}).model == "claude-haiku-5-5"


def test_tier2_prefers_frontier_models():
    d = router.route("debug the failing merge", {"anthropic": "k", "openai": "k"})
    assert d.tier == 2 and d.model == "claude-opus-5-5"
    assert d.candidates[-1] == "smart-agent"


def test_tier2_without_frontier_key_degrades_to_tier1():
    d = router.route("debug the failing merge", {"groq": "k"})
    assert d.model == "gpt-oss-120b" and d.tier == 1
    assert "no Tier 2 key" in d.reason


def test_tier0_ignores_paid_keys():
    assert router.route("clone a/b", {"anthropic": "k"}).model == "smart-agent"


def test_manual_choice_and_missing_key():
    assert router.route("clone a/b", {"openai": "k"}, requested="gpt-4o").model == "gpt-4o"
    d = router.route("summarize a/b", {"anthropic": "k"}, requested="gpt-4o")
    assert d.model == "claude-haiku-5-5" and "no saved key" in d.reason
    assert router.route("summarize a/b", {"anthropic": "k"}, requested="smart-agent").model == "smart-agent"


def test_ollama_only_when_chosen():
    keys = {"ollama_url": "http://localhost:11434"}
    assert router.route("summarize a/b", keys).model == "smart-agent"
    assert router.route("summarize a/b", keys, requested="ollama").model == "ollama"


# ---------- history ----------

def test_clean_history():
    h = [
        {"role": "assistant", "content": "stray"},
        {"role": "user", "content": "a"},
        {"role": "user", "content": "b"},
        {"role": "assistant", "content": "c"},
        {"role": "system", "content": "nope"},
        {"role": "user", "content": "pending"},
    ]
    assert router.clean_history(h) == [{"role": "user", "content": "b"}, {"role": "assistant", "content": "c"}]


# ---------- running a model (fake provider sessions) ----------

class FakeSession:
    def __init__(self, turns, fail=None):
        self.turns = list(turns)
        self.fail = fail
        self.results = []
        self.history = None
        self.allow_tools_seen = []

    def add_history(self, h):
        self.history = h

    def add_user(self, text):
        self.prompt = text

    async def step(self, allow_tools=True):
        self.allow_tools_seen.append(allow_tools)
        if self.fail:
            raise ProviderError(self.fail)
        return self.turns.pop(0)

    def add_tool_results(self, results):
        self.results.extend(results)


@pytest.fixture
def fake_tools(monkeypatch):
    calls = []

    def execute(name, args):
        calls.append((name, args))
        return {"ok": True, "data": {"echo": args}, "error": None, "execution_ms": 1}

    monkeypatch.setattr(router.__dict__["asyncio"], "to_thread", lambda fn, *a: _immediate(fn(*a)))
    from dashboard.mcp_tools.runner import mcp_manager
    monkeypatch.setattr(mcp_manager, "execute_tool", execute)
    return calls


async def _immediate(value):
    return value


def test_one_tool_round_then_answer(monkeypatch, fake_tools):
    session = FakeSession([
        Turn("", [ToolCall("t1", "get_repo_stats", {"owner_repo": "a/b"})], 100, 20),
        Turn("Stars: 5", [], 300, 40),
    ])
    monkeypatch.setattr(router, "make_session", lambda *a: session)
    out = asyncio.run(router.answer("summarize a/b", {"anthropic": "k"}))
    assert out["model"] == "claude-haiku-5-5"
    assert out["content"] == "Stars: 5"
    assert fake_tools == [("get_repo_stats", {"owner_repo": "a/b"})]
    assert session.allow_tools_seen == [True, True]  # could have asked for more tools
    assert out["tool_rounds"] == 1
    assert out["usage"] == {"prompt_tokens": 400, "completion_tokens": 60, "llm_calls": 2}
    assert out["route"]["used_tier"] == 1


def test_answer_without_tools(monkeypatch, fake_tools):
    monkeypatch.setattr(router, "make_session", lambda *a: FakeSession([Turn("Hi!", [], 10, 2)]))
    out = asyncio.run(router.answer("hello there", {"openai": "k"}))
    assert out["content"] == "Hi!" and out["tool_calls"] == [] and fake_tools == []


def test_cascade_falls_back_to_next_model(monkeypatch, fake_tools):
    sessions = {
        "claude-opus-5-5": FakeSession([], fail="Anthropic rate limit hit"),
        "gpt-4o": FakeSession([Turn("from gpt-4o", [], 5, 5)]),
    }
    monkeypatch.setattr(router, "make_session", lambda model_id, *a: sessions[model_id])
    out = asyncio.run(router.answer("debug the merge", {"anthropic": "k", "openai": "k"}))
    assert out["model"] == "gpt-4o"
    assert out["fallbacks"] == [{"model": "claude-opus-5-5", "error": "Anthropic rate limit hit"}]


def test_cascade_ends_at_local_agent(monkeypatch, fake_tools):
    monkeypatch.setattr(router, "make_session", lambda *a: FakeSession([], fail="down"))
    async def local(p, on_event=None, history=None):
        return {"content": "local answer", "tool_calls": [], "usage": None}

    monkeypatch.setattr(router, "run_smart_agent", local)
    out = asyncio.run(router.answer("summarize a/b", {"groq": "k"}))
    assert out["model"] == "smart-agent" and out["content"] == "local answer"
    assert [f["model"] for f in out["fallbacks"]] == ["gpt-oss-120b"]


def test_huge_tool_output_is_truncated_for_the_model():
    big = {"ok": True, "data": {"diff_text": "x" * 50_000}}
    small = router._for_model(big)
    assert small["truncated"] and len(small["data_preview"]) == router.MAX_TOOL_RESULT_CHARS


def test_tool_specs_cover_registry():
    from dashboard.mcp_tools.registry import TOOL_REGISTRY
    specs = router.tool_specs()
    assert {s["name"] for s in specs} == set(TOOL_REGISTRY)
    diff = next(s for s in specs if s["name"] == "compare_branches")
    assert diff["parameters"]["required"] == ["repo_path", "branch_a", "branch_b"]


# ---------- engine: exact token accounting ----------

def test_engine_records_exact_usage(monkeypatch):
    async def fake_answer(prompt, keys, requested, history, on_event=None):
        return {"content": "ok", "tool_calls": [{"name": "x", "arguments": {}, "result": {"ok": True}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "llm_calls": 2},
                "model": "claude-opus-5-5", "latency_ms": 5.0, "fallbacks": [],
                "route": {"tier": 2, "used_tier": 2, "tier_label": "Tier 2 · Reasoning", "reason": "r",
                          "model": "claude-opus-5-5", "used_model": "claude-opus-5-5", "requested": "auto"}}

    monkeypatch.setattr(router, "answer", fake_answer)
    token_tracker.reset()
    res = asyncio.run(engine.ai_engine.execute_query("why", "auto", {"anthropic": "k"}))
    assert res["usage"]["total_tokens"] == 1100
    assert res["usage"]["estimated"] is False
    assert res["usage"]["cost_usd"] == pytest.approx(1000 / 1e6 * 4 + 100 / 1e6 * 20)
    assert res["model_name"] == "Claude Opus 5.5"
    summary = token_tracker.get_summary()
    assert summary["per_model"]["claude-opus-5-5"]["llm_calls"] == 2
    assert summary["total_tool_calls"] == 1


def test_engine_smart_agent_is_estimated_and_free(monkeypatch):
    async def fake_answer(prompt, keys, requested, history, on_event=None):
        return {"content": "local", "tool_calls": [], "usage": None, "model": "smart-agent",
                "latency_ms": 1.0, "fallbacks": [],
                "route": {"tier": 0, "used_tier": 0, "tier_label": "Tier 0 · Deterministic", "reason": "r",
                          "model": "smart-agent", "used_model": "smart-agent", "requested": "auto"}}

    monkeypatch.setattr(router, "answer", fake_answer)
    res = asyncio.run(engine.ai_engine.execute_query("clone a/b"))
    assert res["usage"]["estimated"] is True and res["usage"]["cost_usd"] == 0


# ---------- HTTP ----------

def test_models_endpoint_reflects_saved_keys(tmp_path, monkeypatch):
    from dashboard.auth import AuthStore
    monkeypatch.setattr(server, "auth_store", AuthStore(tmp_path / "a.json"))
    c = TestClient(server.app, base_url="http://127.0.0.1:8501")
    c.post("/api/auth/setup", json={"username": "dev", "password": "correct horse"})
    c.put("/api/settings/keys", json={"anthropic": "sk-ant-xxxxxxxx"})
    models = {m["id"]: m for m in c.get("/api/models").json()["models"]}
    assert models["smart-agent"]["available"] and models["claude-opus-5-5"]["available"]
    assert not models["gpt-4o"]["available"]
    assert models["claude-opus-5-5"]["tier"] == 2


def test_chat_endpoint_passes_history(tmp_path, monkeypatch):
    from dashboard.auth import AuthStore
    monkeypatch.setattr(server, "auth_store", AuthStore(tmp_path / "a.json"))
    monkeypatch.setattr(server.mcp_manager, "is_running", lambda: True)
    seen = {}

    async def fake(prompt, model, api_keys, history):
        seen.update(prompt=prompt, model=model, history=history)
        return {"ok": True, "content": "x"}

    monkeypatch.setattr(server.ai_engine, "execute_query", fake)
    c = TestClient(server.app, base_url="http://127.0.0.1:8501")
    c.post("/api/auth/setup", json={"username": "dev", "password": "correct horse"})
    r = c.post("/api/chat", json={"prompt": "now its branches", "history": [
        {"role": "user", "content": "clone a/b"}, {"role": "assistant", "content": "done"}]})
    assert r.status_code == 200
    assert seen["model"] == "auto" and len(seen["history"]) == 2


# ---------- multi-step ----------

def test_model_can_chain_tool_rounds(monkeypatch, fake_tools):
    session = FakeSession([
        Turn("", [ToolCall("t1", "clone_repo", {"owner_repo": "a/b"})], 10, 1),
        Turn("", [ToolCall("t2", "list_branches", {"repo_path": "a__b"})], 10, 1),
        Turn("main, dev", [], 10, 1),
    ])
    monkeypatch.setattr(router, "make_session", lambda *a: session)
    events = []
    out = asyncio.run(router.answer("set up a/b locally and tell me about its branches", {"openai": "k"},
                                    requested="gpt-4o", on_event=events.append))
    assert [c["name"] for c in out["tool_calls"]] == ["clone_repo", "list_branches"]
    assert out["content"] == "main, dev" and out["tool_rounds"] == 2
    kinds = [e["type"] for e in events]
    assert kinds[:2] == ["route", "model"]
    assert kinds.count("tool_start") == 2 and kinds.count("tool_end") == 2


def test_tool_rounds_are_capped(monkeypatch, fake_tools):
    loop_call = Turn("", [ToolCall("t", "get_status", {"repo_path": "a__b"})], 1, 1)
    session = FakeSession([loop_call, loop_call, loop_call, Turn("stopped", [], 1, 1)])
    monkeypatch.setattr(router, "make_session", lambda *a: session)
    out = asyncio.run(router.answer("summarize a/b", {"openai": "k"}))
    assert out["tool_rounds"] == router.MAX_TOOL_ROUNDS
    assert session.allow_tools_seen[-1] is False  # last turn must answer
    assert len(fake_tools) == router.MAX_TOOL_ROUNDS


@pytest.mark.parametrize("prompt,steps", [
    ("clone a/b and list its branches", ["clone a/b", "list its branches a/b"]),
    ("clone a/b, then show the last 3 commits and then git status",
     ["clone a/b", "show the last 3 commits a/b", "git status a/b"]),
    ("search for black and white themes", ["search for black and white themes"]),
    ("compare main and dev", ["compare main and dev"]),
    ("clone a/b; pull; list branches; git status", ["clone a/b", "pull a/b", "list branches a/b"]),
])
def test_split_steps(prompt, steps):
    assert router.split_steps(prompt) == steps


def test_smart_agent_runs_each_step(fake_tools):
    out = asyncio.run(router.run_smart_agent("clone a/b and list its branches"))
    assert [name for name, _ in fake_tools] == ["clone_repo", "list_branches"]
    assert fake_tools[1][1] == {"repo_path": "a__b"}
    assert [s["text"] for s in out["harness"]["steps"]] == ["clone a/b", "list its branches a/b"]
    assert len(out["tool_calls"]) == 2 and out["usage"] is None


def test_stream_endpoint_sends_progress_then_result(tmp_path, monkeypatch):
    import json as _json
    from dashboard.auth import AuthStore

    monkeypatch.setattr(server, "auth_store", AuthStore(tmp_path / "a.json"))

    async def fake(prompt, model, api_keys, history, on_event=None):
        on_event({"type": "route", "tier": 0})
        on_event({"type": "tool_end", "name": "x", "ok": True})
        return {"ok": True, "content": "final"}

    monkeypatch.setattr(server.ai_engine, "execute_query", fake)
    c = TestClient(server.app, base_url="http://127.0.0.1:8501")
    c.post("/api/auth/setup", json={"username": "dev", "password": "correct horse"})
    r = c.post("/api/chat/stream", json={"prompt": "hi"})
    assert r.status_code == 200
    events = [_json.loads(line) for line in r.text.splitlines() if line]
    assert [e["type"] for e in events] == ["route", "tool_end", "done"]
    assert events[-1]["result"]["content"] == "final"


def test_stream_endpoint_reports_errors(tmp_path, monkeypatch):
    import json as _json
    from dashboard.auth import AuthStore

    monkeypatch.setattr(server, "auth_store", AuthStore(tmp_path / "a.json"))

    async def boom(**kwargs):
        raise RuntimeError("kaput")

    monkeypatch.setattr(server.ai_engine, "execute_query", boom)
    c = TestClient(server.app, base_url="http://127.0.0.1:8501")
    c.post("/api/auth/setup", json={"username": "dev", "password": "correct horse"})
    events = [_json.loads(line) for line in c.post("/api/chat/stream", json={"prompt": "hi"}).text.splitlines()]
    assert events == [{"type": "error", "error": "RuntimeError: kaput"}]
