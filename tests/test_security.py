import subprocess

import pytest

from github_ops_mcp import gh_wrapper, git_wrapper
from github_ops_mcp.sandbox import repo_dir_name, resolve_file_in_repo, resolve_repo_path
from github_ops_mcp.validators import validate_branch, validate_owner_repo


@pytest.mark.parametrize("value", ["facebook/react", "vercel/next.js", "a-b/c_d"])
def test_owner_repo_valid(value):
    assert validate_owner_repo(value) == value


@pytest.mark.parametrize("value", ["react", "a/b/c", "a/b;rm -rf", "", "a/b c", None])
def test_owner_repo_invalid(value):
    with pytest.raises(ValueError):
        validate_owner_repo(value)


@pytest.mark.parametrize("value", ["main", "feature/x", "v1.2"])
def test_branch_valid(value):
    assert validate_branch(value) == value


@pytest.mark.parametrize("value", ["a b", "x;y", "$(id)", "--output=/tmp/x", ""])
def test_branch_invalid(value):
    with pytest.raises(ValueError):
        validate_branch(value)


def test_repo_dir_name():
    assert repo_dir_name("octocat/Hello-World") == "octocat__Hello-World"
    # "../x" passes the owner/repo regex but collapses to one harmless folder name
    assert "/" not in repo_dir_name("../x")


def test_sandbox_blocks_escape(workspace):
    assert resolve_repo_path("acme__demo") == workspace / "acme__demo"
    for bad in ["../", "../../etc", "/etc", "acme__demo/../../x"]:
        with pytest.raises(ValueError):
            resolve_repo_path(bad)


def test_file_in_repo_blocks_escape(workspace):
    (workspace / "acme__x").mkdir(exist_ok=True)
    assert resolve_file_in_repo("acme__x", "src/a.py").name == "a.py"
    with pytest.raises(ValueError):
        resolve_file_in_repo("acme__x", "../other/secret")


@pytest.fixture
def no_subprocess(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


@pytest.mark.parametrize("args", [
    ["push"], ["reset", "--hard"], ["rebase", "main"], ["clean", "-fd"],
    ["config", "x"], ["branch", "-D", "x"], ["branch", "--delete", "x"], [],
])
def test_git_blocked(args, no_subprocess):
    with pytest.raises((PermissionError, ValueError)):
        git_wrapper.run_git(args)
    assert no_subprocess == []


def test_git_allowed_runs_without_shell(no_subprocess):
    git_wrapper.run_git(["status"])
    assert no_subprocess == [["git", "status"]]


@pytest.mark.parametrize("args", [
    ["repo", "delete", "a/b"], ["repo", "edit", "a/b"], ["repo", "create", "x"],
    ["auth", "token"], ["secret", "list"], ["api", "user"], ["api", "graphql"], [],
])
def test_gh_blocked(args, no_subprocess):
    with pytest.raises((PermissionError, ValueError)):
        gh_wrapper.run_gh(args)
    assert no_subprocess == []


def test_gh_allowed(no_subprocess):
    gh_wrapper.run_gh(["api", "repos/a/b/languages"])
    assert no_subprocess == [["gh", "api", "repos/a/b/languages"]]


@pytest.mark.parametrize("value", ["-f", "--orphan", "a..b", "main..dev", "../x"])
def test_branch_rejects_options_and_ranges(value):
    with pytest.raises(ValueError):
        validate_branch(value)


# ---------- MCP server over HTTP ----------

def test_mcp_registers_all_tools():
    import asyncio
    from github_ops_mcp.server import TOOLS, build_server
    names = {t.name for t in asyncio.run(build_server().list_tools())}
    assert len(names) == len(TOOLS) == 25


def test_mcp_http_requires_token_and_local_host():
    from starlette.testclient import TestClient
    from github_ops_mcp.server import build_server

    app = build_server("secret-token", "127.0.0.1", 8000).streamable_http_app()
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    headers = {"Accept": "application/json, text/event-stream", "Host": "127.0.0.1:8000"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        assert c.post("/mcp", json=init, headers=headers).status_code == 401
        assert c.post("/mcp", json=init, headers={**headers, "Authorization": "Bearer wrong"}).status_code == 401
        ok = {**headers, "Authorization": "Bearer secret-token"}
        assert c.post("/mcp", json=init, headers=ok).status_code == 200
        assert c.post("/mcp", json=init, headers={**ok, "Host": "evil.example:8000"}).status_code == 421
        assert c.post("/mcp", json=init, headers={**ok, "Origin": "https://evil.example"}).status_code == 403
