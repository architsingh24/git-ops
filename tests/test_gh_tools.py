"""gh-backed tools, with the gh CLI stubbed out (no network)."""
from github_ops_mcp.tools import discovery, issues_prs, repo_stats, repo_summary


def test_language_breakdown(monkeypatch):
    monkeypatch.setattr(repo_stats, "run_gh_json", lambda a: ({"Python": 300, "C": 100}, "", 0))
    assert repo_stats.get_language_breakdown("a/b")["data"] == {"languages": {"Python": 75.0, "C": 25.0}}


def test_invalid_repo_never_reaches_gh(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("gh should not be called")
    monkeypatch.setattr(repo_stats, "run_gh_json", boom)
    assert not repo_stats.get_repo_stats("not-a-repo")["ok"]


def test_pr_check_rollup(monkeypatch):
    prs = [
        {"number": 1, "title": "a", "author": {"login": "x"}, "statusCheckRollup": [{"conclusion": "FAILURE"}]},
        {"number": 2, "title": "b", "author": {"login": "y"}, "statusCheckRollup": [{"conclusion": "SUCCESS"}]},
        {"number": 3, "title": "c", "author": None, "statusCheckRollup": [{"state": "PENDING"}]},
        {"number": 4, "title": "d", "author": {"login": "z"}, "statusCheckRollup": []},
    ]
    monkeypatch.setattr(issues_prs, "run_gh_json", lambda a: (prs, "", 0))
    rows = issues_prs.list_pull_requests("a/b")["data"]["prs"]
    assert [r["checks_status"] for r in rows] == ["failing", "passing", "pending", "none"]


def test_readme_truncation(monkeypatch):
    monkeypatch.setattr(discovery, "run_gh", lambda a: ("x" * 9000, "", 0))
    d = discovery.summarize_readme("a/b")["data"]
    assert d["truncated"] and len(d["readme_text"]) == 8000


def test_summary_collects_warnings(monkeypatch):
    monkeypatch.setattr(repo_stats, "run_gh_json", lambda a: (None, "boom", 1))
    monkeypatch.setattr(discovery, "run_gh", lambda a: ("readme", "", 0))
    d = repo_summary.generate_repo_summary("a/b")["data"]
    assert d["readme_summary_text"] == "readme"
    assert d["stats"] is None and len(d["warnings"]) >= 5
