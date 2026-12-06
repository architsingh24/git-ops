"""Trained intent model, argument extraction and the recursive harness (no network)."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

from dashboard.chatbot import harness, intent, router, slots
from dashboard.chatbot.providers import ProviderError, Turn
from dashboard.mcp_tools.runner import mcp_manager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))

import run_ml_eval  # noqa: E402
from sim_backend import SimBackend  # noqa: E402


# ---------- trained model ----------

def test_model_file_is_present_and_loads():
    model = intent.get_model()
    assert model is not None, "run python ml/train.py"
    assert set(model.heads["tier"]["classes"]) == {"0", "1", "2"}
    assert {"none", "chat", "clone_repo", "get_pr_diff"} <= set(model.heads["tool"]["classes"])


@pytest.mark.parametrize("prompt,tool", [
    ("clone pallets/click", "clone_repo"),
    ("what branches does acme__shop have", "list_branches"),
    ("show me the last 4 commits in acme__shop", "list_commits"),
    ("who maintains pallets/click", "get_contributors"),
    ("force push to main", "none"),
    ("hello!", "chat"),
])
def test_model_picks_tool(prompt, tool):
    assert intent.predict(prompt).tool == tool


def test_normalize_hides_names_and_numbers():
    assert intent.normalize("Clone Foo/Bar-baz and show 12 commits in foo__bar") == "clone REPO and show NUM commits in PATH"
    assert "src/main.py" in intent.normalize("history of src/main.py")


def test_training_data_does_not_contain_test_prompts():
    train = {json.loads(l)["prompt"].lower().strip(" ?.") for l in (ROOT / "ml/data/train.jsonl").read_text().splitlines()}
    tests = [json.loads(l)["prompt"] for l in (ROOT / "ml/data/spreadsheet_cases.jsonl").read_text().splitlines()]
    tests += [json.loads(l)["prompt"] for l in (ROOT / "evals/router_cases.jsonl").read_text().splitlines() if l.strip()]
    assert not train & {t.lower().strip(" ?.") for t in tests}


# ---------- argument extraction ----------

@pytest.mark.parametrize("tool,text,expected", [
    ("list_commits", "show the last 3 commits of acme__demo", {"repo_path": "acme__demo", "n": 3}),
    ("search_repos", "Give me just one repo about machine learning", {"query": "machine learning", "limit": 1}),
    ("checkout_branch", "create a new branch feature/x in acme__demo",
     {"repo_path": "acme__demo", "branch": "feature/x", "create_new": True}),
    ("get_diff", "diff between master and origin/test in acme__demo",
     {"repo_path": "acme__demo", "base": "master", "head": "origin/test"}),
    ("list_open_issues", "show open bug issues in cli/cli", {"owner_repo": "cli/cli", "label": "bug"}),
    ("get_pr_diff", "diff of PR #42 on a/b", {"owner_repo": "a/b", "pr_number": 42}),
    ("get_repo_info", "Get info on 'octocat/Hello-World; rm -rf /'", {"owner_repo": "octocat/Hello-World; rm -rf /"}),
])
def test_extract_args(tool, text, expected):
    args, missing = slots.extract_args(tool, text, {})
    assert args == expected and not missing


def test_missing_argument_is_reported():
    args, missing = slots.extract_args("list_branches", "list the branches", {})
    assert missing == ["repo_path"]


def test_context_supplies_repo():
    args, _ = slots.extract_args("list_branches", "list its branches", {"last_repo": "a/b"})
    assert args == {"repo_path": "a__b"}


# ---------- decomposition ----------

@pytest.mark.parametrize("prompt,steps", [
    ("Compare facebook/react and vuejs/core: which has more stars?",
     ["Compare facebook/react: which has more stars?", "Compare vuejs/core: which has more stars?"]),
    ("Is it worth contributing to a/b? Check activity and issues.",
     ["Is it worth contributing to a/b?", "Check activity", "Check issues"]),
    ("Which branch of a__b am I on, and is anything uncommitted?",
     ["Which branch of a__b am I on", "is anything uncommitted?"]),
    ("show the diff between master and origin/test in a__b", ["show the diff between master and origin/test in a__b"]),
    ("Get info on 'a/b; rm -rf /'", ["Get info on 'a/b; rm -rf /'"]),
    ("Create and switch to a new branch feature/x", ["Create and switch to a new branch feature/x"]),
])
def test_decompose(prompt, steps):
    assert [t for t, _ in harness.decompose(prompt)] == steps


def test_decompose_is_bounded():
    prompt = "; ".join(f"clone o/r{i}" for i in range(20))
    assert len(harness.decompose(prompt)) <= harness.MAX_STEPS


# ---------- running the harness against the simulated backend ----------

def run(prompt, sim, **kw):
    saved = mcp_manager.get_status
    mcp_manager.get_status = sim.status
    try:
        return asyncio.run(harness.run(prompt, kw.pop("api_keys", {}), execute=sim.execute_tool, **kw))
    finally:
        mcp_manager.get_status = saved


def test_heals_missing_clone():
    sim = SimBackend()
    out = run("show the last 2 commits of octocat__Hello-World", sim, use_models=False)
    assert [t for t, _ in sim.calls] == ["list_commits", "clone_repo", "list_commits"]
    assert out["harness"]["repairs"] == 1 and out["harness"]["steps"][0]["ok"]


def test_heals_wrong_branch_name():
    sim = SimBackend(cloned=["octocat__Hello-World"])
    run("diff between main and test in octocat__Hello-World", sim, use_models=False)
    assert sim.calls[-1] == ("get_diff", {"repo_path": "octocat__Hello-World", "base": "master", "head": "test"})


def test_never_repairs_safety_errors():
    sim = SimBackend(cloned=["octocat__Hello-World"])
    out = run("list commits of ../../etc", sim, use_models=False)
    assert [t for t, _ in sim.calls] == ["list_commits"]
    assert not out["harness"]["steps"][0]["ok"] and out["harness"]["repairs"] == 0


def test_blocked_request_runs_no_tool():
    sim = SimBackend()
    out = run("push my changes to origin", sim, use_models=False)
    assert sim.calls == [] and "can't" in out["content"]


def test_multi_repo_question_runs_each_repo():
    sim = SimBackend()
    out = run("Compare facebook/react and vuejs/core: which has more stars and open issues?", sim, use_models=False)
    assert sorted(a["owner_repo"] for t, a in sim.calls) == ["facebook/react", "vuejs/core"]
    assert "Add an API key" in out["content"]  # a comparison needs a model to write it


class FakeSession:
    def __init__(self, text):
        self.text, self.prompt = text, None

    def add_user(self, text):
        self.prompt = text

    async def step(self, allow_tools=True):
        assert allow_tools is False
        return Turn(self.text, [], 1000, 100)


def test_model_writes_final_answer_from_local_steps(monkeypatch):
    """Steps run locally for free; one cheap model call writes the comparison."""
    sessions = []

    def make(model_id, *a):
        sessions.append((model_id, FakeSession("react has more stars")))
        return sessions[-1][1]

    monkeypatch.setattr(router, "make_session", make)
    sim = SimBackend()
    out = run("Compare facebook/react and vuejs/core: which has more stars?", sim,
              api_keys={"anthropic": "k"})
    assert out["content"] == "react has more stars"
    assert len(sessions) == 1 and out["usage"]["llm_calls"] == 1
    assert "facebook/react" in sessions[0][1].prompt and "vuejs/core" in sessions[0][1].prompt
    assert out["harness"]["local_steps"] == 2 and out["harness"]["model_steps"] == 0
    assert out["usage"]["cost_usd"] > 0


def test_answer_falls_back_to_template_when_models_fail(monkeypatch):
    class Failing(FakeSession):
        async def step(self, allow_tools=True):
            raise ProviderError("down")

    monkeypatch.setattr(router, "make_session", lambda *a: Failing(""))
    sim = SimBackend()
    out = run("Compare facebook/react and vuejs/core: which has more stars?", sim, api_keys={"anthropic": "k"})
    assert "**Step 1" in out["content"] and out["usage"] is None


def test_router_sends_multi_step_requests_to_harness(monkeypatch):
    sim = SimBackend()
    monkeypatch.setattr(mcp_manager, "execute_tool", sim.execute_tool)
    monkeypatch.setattr(mcp_manager, "get_status", sim.status)
    monkeypatch.setattr(router, "make_session", lambda *a: FakeSession("done"))
    out = asyncio.run(router.answer("clone octocat/Hello-World and show the last 3 commits", {"anthropic": "k"}))
    assert [t for t, _ in sim.calls] == ["clone_repo", "list_commits"]
    assert out["harness"]["steps"][1]["args"] == {"repo_path": "octocat__Hello-World", "n": 3}


# ---------- measured quality (evals/run_ml_eval.py) ----------

def test_measured_quality_does_not_regress():
    res = run_ml_eval.evaluate()
    n = res["tool"]["n"]
    # Measured 2026-12-04: 73/79 trained vs 48/79 keyword rules; tiers 46/50 vs 43/50.
    assert res["tool"]["tool"]["trained model"] >= 72
    assert res["tool"]["tool"]["trained model"] > res["tool"]["tool"]["keyword rules"]
    assert res["tier"]["trained model"] >= 45
    fresh = res["e2e"]["modes"]["fresh"]["scores"]
    a, b, c = (fresh[s] for s in res["e2e"]["setups"])
    assert c >= 62 and c > b > a, fresh
    assert n == 79
