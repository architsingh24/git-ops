import inspect

import pytest
from fastapi.testclient import TestClient

from dashboard import server
from dashboard.chatbot import smart_agent
from dashboard.mcp_tools.registry import TOOL_REGISTRY
from dashboard.mcp_tools.runner import mcp_manager
from github_ops_mcp import server as mcp_server


def _signature_params(fn):
    return inspect.signature(fn).parameters


def test_registry_covers_every_server_tool():
    import asyncio
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == set(TOOL_REGISTRY)


@pytest.mark.parametrize("name", sorted(TOOL_REGISTRY))
def test_registry_params_match_signatures(name):
    meta = TOOL_REGISTRY[name]
    params = _signature_params(meta["fn"])
    declared = meta.get("params", {})
    unknown = set(declared) - set(params)
    assert not unknown, f"{name}: registry declares params the tool doesn't take: {unknown}"
    required = {p for p, v in params.items() if v.default is inspect.Parameter.empty}
    declared_required = {p for p, v in declared.items() if v.get("required")}
    assert required == declared_required, name


PROMPTS = [
    "summarize facebook/react", "summarize readme of facebook/react", "search for mcp servers",
    "clone octocat/Hello-World", "pull acme/demo", "show 3 commits in acme/demo",
    "file history in acme/demo", "list branches in acme/demo", "checkout dev branch acme/demo",
    "switch to dev branch", "compare branches in acme/demo", "branch protection facebook/react",
    "diff acme/demo", "diff for pr #12 on a/b", "status acme/demo", "open issues on a/b",
    "pull requests on a/b", "contributors of a/b", "languages of a/b", "license of a/b",
    "releases of a/b", "stats for a/b", "a/b", "something random",
]


@pytest.mark.parametrize("prompt", PROMPTS)
def test_smart_agent_calls_tools_with_valid_args(prompt, monkeypatch):
    """Every route the built-in agent can take must bind to the real tool signature."""
    seen = []

    def fake_execute(tool_name, arguments):
        fn = TOOL_REGISTRY[tool_name]["fn"]
        inspect.signature(fn).bind(**arguments)  # raises TypeError on mismatch
        seen.append(tool_name)
        return {"ok": False, "data": None, "error": "stubbed", "execution_ms": 0}

    monkeypatch.setattr(mcp_manager, "execute_tool", fake_execute)
    monkeypatch.setattr(mcp_manager, "get_status", lambda: {"cloned_repos": []})
    text, tool, args, _ = smart_agent.BuiltInSmartAgent.plan_and_execute(prompt)
    assert seen == ([tool] if tool else [])  # chat ("something random") runs no tool
    assert isinstance(text, str)


def test_diff_formatting_handles_dict_payload(monkeypatch):
    monkeypatch.setattr(mcp_manager, "execute_tool",
                        lambda n, a: {"ok": True, "data": {"diff_text": "+line", "files_changed": 1}, "error": None})
    monkeypatch.setattr(mcp_manager, "get_status", lambda: {"cloned_repos": []})
    for prompt in ["diff acme/demo", "diff for pr #3 on a/b"]:
        text, *_ = smart_agent.BuiltInSmartAgent.plan_and_execute(prompt)
        assert "+line" in text


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A signed-in client backed by a throwaway account file."""
    from dashboard.auth import AuthStore
    monkeypatch.setattr(server, "auth_store", AuthStore(tmp_path / "auth.json"))
    # No `with` block: skip startup events so the MCP subprocess isn't spawned.
    c = TestClient(server.app, base_url="http://127.0.0.1:8501")
    assert c.post("/api/auth/setup", json={"username": "dev", "password": "correct horse"}).status_code == 200
    return c


def test_api_allows_same_origin(client):
    assert client.get("/api/tools").status_code == 200
    r = client.get("/api/tools", headers={"Origin": "http://127.0.0.1:8501"})
    assert r.status_code == 200
    assert r.json()["count"] == len(TOOL_REGISTRY)


def test_api_rejects_foreign_origin(client, monkeypatch):
    called = []
    monkeypatch.setattr(mcp_manager, "execute_tool", lambda *a: called.append(a))
    r = client.post("/api/tools/execute", json={"tool_name": "get_repo_info", "arguments": {}},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and called == []


def test_api_rejects_foreign_host(client):
    r = client.get("/api/status", headers={"Host": "attacker.example:8501"})
    assert r.status_code == 403


def test_cors_preflight_not_granted_to_other_sites(client):
    r = client.options("/api/chat", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") is None
    assert r.status_code in (400, 403)


# Success payloads in the exact shape each tool returns.
OK_PAYLOADS = {
    "list_commits": {"commits": [{"hash": "abcdef1234", "author": "Ann", "date": "2026-01-01", "message": "fix bug"}]},
    "get_file_history": {"commits": [{"hash": "abcdef1234", "author": "Ann", "date": "2026-01-01", "message": "fix bug"}]},
    "list_branches": {"branches": ["main", "dev", "remotes/origin/main"], "current": "main"},
    "list_open_issues": {"issues": [{"number": 7, "title": "crash on start", "labels": [], "created_at": "x"}]},
    "list_pull_requests": {"prs": [{"number": 9, "title": "add feature", "checks_status": "passing", "author": "bob"}]},
    "get_contributors": {"contributors": [{"username": "ann", "contributions": 42}]},
    "get_releases": {"releases": [{"tag": "v1.0", "name": "One", "published_at": "2026-01-01"}]},
    "get_repo_stats": {"stars": 1234, "forks": 5, "watchers": 6, "open_issues": 7, "open_prs": 8},
    "clone_repo": {"repo_path": "/ws/a__b", "already_existed": False},
    "generate_repo_summary": {"stats": {"stars": 1}, "contributors": [{"username": "ann", "contributions": 1}],
                              "languages": {"Python": 100.0}, "topics": ["mcp"], "license": "MIT",
                              "latest_release": {"tag": "v1.0"}, "readme_summary_text": "hi", "warnings": []},
}
EXPECTED = {
    "list_commits": ["abcdef1", "fix bug"], "get_file_history": ["abcdef1"],
    "list_branches": ["`dev`", "origin/main"], "list_open_issues": ["#7", "crash on start"],
    "list_pull_requests": ["#9", "bob", "passing"], "get_contributors": ["ann", "42"],
    "get_releases": ["v1.0"], "get_repo_stats": ["1,234"], "clone_repo": ["/ws/a__b"],
    "generate_repo_summary": ["ann", "v1.0", "MIT"],
}
PROMPT_FOR = {
    "list_commits": "show 3 commits in a/b", "get_file_history": "file history in a/b",
    "list_branches": "list branches in a/b", "list_open_issues": "open issues on a/b",
    "list_pull_requests": "pull requests on a/b", "get_contributors": "contributors of a/b",
    "get_releases": "releases of a/b", "get_repo_stats": "stats for a/b",
    "clone_repo": "clone a/b", "generate_repo_summary": "summarize a/b",
}


@pytest.mark.parametrize("tool", sorted(OK_PAYLOADS))
def test_formatters_render_real_tool_output(tool, monkeypatch):
    monkeypatch.setattr(mcp_manager, "execute_tool",
                        lambda n, a: {"ok": True, "data": OK_PAYLOADS[n], "error": None})
    monkeypatch.setattr(mcp_manager, "get_status", lambda: {"cloned_repos": []})
    text, used, *_ = smart_agent.BuiltInSmartAgent.plan_and_execute(PROMPT_FOR[tool])
    assert used == tool
    for needle in EXPECTED[tool]:
        assert needle in text, f"{tool}: {needle!r} missing from:\n{text}"
