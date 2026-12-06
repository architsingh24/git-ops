from github_ops_mcp.tools import branches, comparison, setup


def data(result):
    assert result["ok"], result["error"]
    return result["data"]


def test_list_branches(repo):
    d = data(branches.list_branches(repo))
    assert d["current"] == "main"
    assert set(d["branches"]) >= {"main", "dev"}


def test_list_commits_and_bounds(repo):
    commits = data(branches.list_commits(repo, n=5))["commits"]
    assert [c["message"] for c in commits] == ["second", "first"]
    assert len(data(branches.list_commits(repo, n=1))["commits"]) == 1
    assert len(data(branches.list_commits(repo, n=10_000))["commits"]) == 2  # clamped, no error


def test_file_history(repo):
    commits = data(branches.get_file_history(repo, "README.md"))["commits"]
    assert len(commits) == 2
    assert not branches.get_file_history(repo, "../../etc/passwd")["ok"]


def test_checkout(repo):
    assert data(branches.checkout_branch(repo, "dev"))["success"]
    assert data(branches.checkout_branch(repo, "feature/x", create_new=True))["success"]
    assert not branches.checkout_branch(repo, "bad name")["ok"]


def test_status(repo, workspace):
    (workspace / repo / "README.md").write_text("changed\n")
    (workspace / repo / "new.txt").write_text("x\n")
    d = data(comparison.get_status(repo))
    assert d["unstaged"] == ["README.md"]
    assert d["untracked"] == ["new.txt"]


def test_diff_between_branches(repo):
    d = data(comparison.get_diff(repo, "main", "dev"))
    assert d["files_changed"] == 1
    assert "app.py" in d["diff_text"]


def test_diff_uncommitted(repo, workspace):
    assert data(comparison.get_diff(repo))["files_changed"] == 0
    (workspace / repo / "README.md").write_text("changed\n")
    d = data(comparison.get_diff(repo))
    assert d["files_changed"] == 1 and "+changed" in d["diff_text"]


def test_diff_requires_both_refs(repo):
    assert not comparison.get_diff(repo, base="main")["ok"]


def test_compare_branches(repo):
    assert data(comparison.compare_branches(repo, "main", "dev")) == {"ahead": 0, "behind": 1}


def test_repo_path_outside_workspace_rejected():
    assert not comparison.get_status("../")["ok"]
    assert not setup.pull_latest("/etc")["ok"]


def test_clone_is_noop_when_present(repo, workspace):
    d = data(setup.clone_repo("acme/demo"))
    assert d == {"repo_path": str(workspace / repo), "already_existed": True}
