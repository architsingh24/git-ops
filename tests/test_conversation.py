"""The chatbot following instructions in the message and talking with the user (no network)."""
import asyncio
import sys
from pathlib import Path

import pytest

from dashboard.chatbot import directives, router
from dashboard.chatbot.models import SMART_AGENT
from dashboard.chatbot.smart_agent import CLARIFY_PREFIX
from dashboard.mcp_tools.runner import mcp_manager

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
from sim_backend import SimBackend  # noqa: E402


# ---------- reading instructions ----------

@pytest.mark.parametrize("prompt,target,sticky,cleaned", [
    ("use smart agent to search for repo about mcp", SMART_AGENT, False, "search for repo about mcp"),
    ("search for mcp servers using the smart agent", SMART_AGENT, False, "search for mcp servers"),
    ("ask haiku: summarize pallets/flask", "claude-haiku-5-5", False, "summarize pallets/flask"),
    ("summarize pallets/flask with gemini", "@gemini", False, "summarize pallets/flask"),
    ("From now on, use opus.", "claude-opus-5-5", True, ""),
    ("switch to gemini", "@gemini", True, ""),
    ("go back to auto", "auto", True, ""),
    ("do it for free: list branches of a__b", SMART_AGENT, False, "list branches of a__b"),
    ("list branches of a__b without paid models", SMART_AGENT, False, "list branches of a__b"),
])
def test_parse_instruction(prompt, target, sticky, cleaned):
    d = directives.parse(prompt)
    assert (d.target, d.sticky, d.cleaned) == (target, sticky, cleaned)


@pytest.mark.parametrize("prompt", [
    "find repos built with gemini",
    "search for repos that use gemini",
    "find repos with gemini",
    "compare a/b with c/d",
    "list issues on facebook/react",
])
def test_searches_are_not_instructions(prompt):
    assert directives.parse(prompt) is None


def test_provider_resolves_to_tier_model():
    keys = {"anthropic": "k"}
    assert directives.resolve("@anthropic", 2, keys) == "claude-opus-5-5"
    assert directives.resolve("@anthropic", 1, keys) == "claude-haiku-5-5"


# ---------- answering ----------

@pytest.fixture
def sim(monkeypatch):
    backend = SimBackend()
    monkeypatch.setattr(mcp_manager, "execute_tool", backend.execute_tool)
    monkeypatch.setattr(mcp_manager, "get_status", backend.status)

    def no_model(*a):
        raise AssertionError("no paid model should be called")

    monkeypatch.setattr(router, "make_session", no_model)
    return backend


def ask(prompt, keys=None, history=None):
    return asyncio.run(router.answer(prompt, keys or {}, history=history))


def test_smart_agent_instruction_beats_saved_gemini_key(sim):
    out = ask("use smart agent to search for repos about mcp", {"gemini": "k"})
    assert out["model"] == SMART_AGENT
    assert sim.calls == [("search_repos", {"query": "mcp"})]
    assert out["route"]["reason"].startswith("you asked for Smart Agent")


def test_sticky_instruction_is_acknowledged_without_running_tools(sim):
    out = ask("from now on use the smart agent", {"gemini": "k"})
    assert sim.calls == [] and "from now on" in out["content"]
    assert out["route"]["directive"] == {"model": SMART_AGENT, "sticky": True, "label": "Smart Agent (local, free)"}


def test_asking_for_a_model_without_key_says_so(sim):
    out = ask("use claude from now on", {"gemini": "k"})
    assert "no Anthropic API key" in out["content"]


def test_substitution_is_explained(monkeypatch, sim):
    from dashboard.chatbot.providers import Turn

    class Session:
        def add_history(self, h): pass
        def add_user(self, t): pass
        async def step(self, allow_tools=True): return Turn("summary", [], 1, 1)

    monkeypatch.setattr(router, "make_session", lambda *a: Session())
    out = ask("summarize octocat/Hello-World using opus", {"gemini": "k"})
    assert out["content"].startswith("_You asked for Claude Opus 5.5, but there's no key saved")


def test_missing_repository_is_asked_for_then_used(sim):
    first = ask("show the last 2 commits")
    assert first["content"].startswith(CLARIFY_PREFIX) and sim.calls == []
    history = [{"role": "user", "content": "show the last 2 commits"},
               {"role": "assistant", "content": first["content"]}]
    ask("octocat/Hello-World", history=history)
    assert ("list_commits", {"repo_path": "octocat__Hello-World", "n": 2}) in sim.calls


def test_earlier_repository_is_remembered(sim):
    history = [{"role": "user", "content": "clone octocat/Hello-World"},
               {"role": "assistant", "content": "Cloned."}]
    ask("now list its branches", history=history)
    assert sim.calls[0] == ("list_branches", {"repo_path": "octocat__Hello-World"})


@pytest.mark.parametrize("prompt,expected", [
    ("hello", "Hi! I'm GitOps AI"),
    ("thanks!", "You're welcome"),
    ("what can you do?", "Here's what I can do"),
])
def test_free_agent_small_talk(sim, prompt, expected):
    out = ask(prompt)
    assert expected in out["content"] and sim.calls == []


# ---------- "the same task" ----------

def test_same_task_with_smart_agent_reruns_previous_request(sim):
    history = [{"role": "user", "content": "search repo with most stars"},
               {"role": "assistant", "content": "Here are the most starred repositories ..."}]
    out = ask("use smart agent for the same task", {"gemini": "k"}, history=history)
    assert out["model"] == SMART_AGENT
    assert sim.calls == [("search_repos", {"query": "stars:>1000", "sort": "stars"})]


@pytest.mark.parametrize("prompt", ["the same task", "do that again", "same thing please", "the previous one"])
def test_refer_back(prompt):
    history = [{"role": "user", "content": "use opus to list branches of a/b"},
               {"role": "assistant", "content": "..."}]
    assert router.refer_back(prompt, history) == "list branches of a/b"


def test_refer_back_leaves_real_requests_alone():
    history = [{"role": "user", "content": "list branches of a/b"}]
    assert router.refer_back("show this repo's issues", history) == "show this repo's issues"


@pytest.mark.parametrize("text,sort,query", [
    ("search repo with most stars", "stars", "stars:>1000"),
    ("find the most starred python repos", "stars", "python"),
    ("most popular rust projects", "stars", "rust"),
    ("recently updated mcp repos", "updated", "mcp"),
])
def test_search_sort_words(text, sort, query):
    from dashboard.chatbot.slots import extract_args
    args, _ = extract_args("search_repos", text)
    assert (args.get("sort"), args["query"]) == (sort, query)


# ---------- not understood: offer choices ----------

def test_unclear_message_offers_numbered_choices_then_runs_the_pick(sim, monkeypatch):
    from dashboard.chatbot import intent
    from dashboard.chatbot.smart_agent import CHOICE_PREFIX
    real = intent.predict
    unsure = intent.Prediction("generate_repo_summary", 0.12, 1, 0.9,
                               [("generate_repo_summary", 0.12), ("chat", 0.1), ("get_repo_info", 0.09)])
    monkeypatch.setattr(intent, "predict", lambda text: unsure if "interesting" in text else real(text))
    first = ask("anything interesting going on with octocat/Hello-World")
    assert first["content"].startswith(CHOICE_PREFIX) and sim.calls == []
    history = [{"role": "user", "content": "anything interesting going on with octocat/Hello-World"},
               {"role": "assistant", "content": first["content"]}]
    ask("1", history=history)
    assert sim.calls and sim.calls[0][1].get("owner_repo") == "octocat/Hello-World"


@pytest.mark.parametrize("answer,expected", [
    ("2", "list open issues on a/b"), ("the second one", "list open issues on a/b"),
    ("option 1", "clone a/b"), ("#1", "clone a/b"), ("4", None), ("show me commits", None),
])
def test_picked_option(answer, expected):
    from dashboard.chatbot.smart_agent import CHOICE_PREFIX, picked_option
    reply = f"{CHOICE_PREFIX} Did you mean:\n\n**1.** clone a/b\n**2.** list open issues on a/b\n\nReply with a number."
    assert picked_option(answer, reply) == expected


def test_confident_messages_still_run_directly(sim):
    ask("list branches of octocat__Hello-World")
    assert sim.calls[0] == ("list_branches", {"repo_path": "octocat__Hello-World"})
