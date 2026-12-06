"""
A simulated GitHub + git backend for offline end-to-end evaluation.

It stands in for `mcp_manager.execute_tool`: same tool names, same argument
checking (the real validators and sandbox functions are reused), the same
error messages as the real tools, and a small fixed world of repositories.
No network, no `gh`, no files written.

World:
  GitHub repositories: octocat/Hello-World (branches master, test),
  facebook/react, cli/cli, modelcontextprotocol/python-sdk, vuejs/core
  (branch main). Anything else "doesn't exist".
  Workspace: starts empty unless `cloned` is given; clone_repo adds to it.
"""

from __future__ import annotations

import inspect
from typing import Any, Dict, Iterable, List, Optional

from dashboard.mcp_tools.registry import TOOL_REGISTRY
from github_ops_mcp.config import WORKSPACE_ROOT
from github_ops_mcp.sandbox import resolve_file_in_repo, resolve_repo_path
from github_ops_mcp.validators import validate_branch, validate_owner_repo

REPOS: Dict[str, Dict[str, Any]] = {
    "octocat/Hello-World": {"default": "master", "branches": ["master", "test"], "files": ["README"],
                            "stars": 2700, "license": None, "topics": [], "releases": []},
    "facebook/react": {"default": "main", "branches": ["main"], "files": ["README.md", "package.json"],
                       "stars": 240000, "license": "MIT License", "topics": ["javascript", "react", "ui"],
                       "releases": [{"tag": "v19.1.0"}]},
    "cli/cli": {"default": "trunk", "branches": ["trunk"], "files": ["README.md"], "stars": 40000,
                "license": "MIT License", "topics": ["cli", "github"], "releases": [{"tag": "v2.70.0"}] * 5},
    "modelcontextprotocol/python-sdk": {"default": "main", "branches": ["main"], "files": ["README.md"],
                                        "stars": 20000, "license": "MIT License", "topics": ["mcp"],
                                        "releases": [{"tag": "v1.30.0"}]},
    "vuejs/core": {"default": "main", "branches": ["main"], "files": ["README.md"], "stars": 50000,
                   "license": "MIT License", "topics": ["vue"], "releases": [{"tag": "v3.5.0"}]},
}


def _ok(data: Any) -> Dict[str, Any]:
    return {"ok": True, "data": data, "error": None, "execution_ms": 0.1}


def _fail(error: str) -> Dict[str, Any]:
    return {"ok": False, "data": None, "error": error, "execution_ms": 0.1}


class SimBackend:
    def __init__(self, cloned: Iterable[str] = ()):
        self.cloned = {c: {"branch": REPOS[c.replace("__", "/", 1)]["default"]} for c in cloned}
        self.calls: List[tuple] = []

    # ------------------------------------------------------------ helpers
    def status(self) -> Dict[str, Any]:
        return {"cloned_repos": sorted(self.cloned)}

    def _repo(self, owner_repo: str) -> Dict[str, Any]:
        validate_owner_repo(owner_repo)
        if owner_repo not in REPOS:
            raise LookupError(f"GraphQL: Could not resolve to a Repository with the name '{owner_repo}'.")
        return REPOS[owner_repo]

    def _local(self, repo_path: str) -> tuple:
        path = resolve_repo_path(repo_path)  # raises ValueError outside the workspace
        name = str(path.relative_to(WORKSPACE_ROOT))
        if name not in self.cloned:
            raise FileNotFoundError(f"[Errno 2] No such file or directory: '{path}'")
        return name, REPOS[name.replace("__", "/", 1)]

    def _ref(self, repo: Dict[str, Any], ref: str) -> None:
        validate_branch(ref)
        names = set(repo["branches"]) | {f"origin/{b}" for b in repo["branches"]}
        if ref not in names and ref != "HEAD":
            raise RuntimeError(f"fatal: ambiguous argument '{ref}': unknown revision or path not in the working tree.")

    # ------------------------------------------------------------ dispatch
    def execute_tool(self, tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append((tool, dict(args)))
        if tool not in TOOL_REGISTRY:
            return _fail(f"Unknown tool: '{tool}'.")
        try:
            inspect.signature(TOOL_REGISTRY[tool]["fn"]).bind(**args)
        except TypeError as e:
            return _fail(f"Invalid arguments for {tool}: {e}")
        try:
            return _ok(getattr(self, tool)(**args))
        except ValueError as e:
            return _fail(str(e))
        except FileNotFoundError as e:
            return _fail(f"not found: {e}")
        except (LookupError, RuntimeError) as e:
            return _fail(str(e))

    # ------------------------------------------------------------ GitHub tools
    def search_repos(self, query: str, limit: int = 5, sort: str = "best-match"):
        hits = [r for r in REPOS if any(w in r.lower() for w in query.lower().split())]
        if "zzqxk" in query:
            hits = []
        if sort == "stars":
            hits = sorted(hits or list(REPOS), key=lambda r: -REPOS[r]["stars"])
        return [{"full_name": r, "description": "", "stars": REPOS[r]["stars"], "url": f"https://github.com/{r}"}
                for r in (hits or list(REPOS))[:limit]]

    def get_repo_info(self, owner_repo: str):
        r = self._repo(owner_repo)
        return {"description": "", "stars": r["stars"], "default_branch": r["default"],
                "open_issues": 10, "open_prs": 5, "license": r["license"]}

    def summarize_readme(self, owner_repo: str):
        self._repo(owner_repo)
        return {"readme_text": "Hello World!", "truncated": False}

    def get_repo_stats(self, owner_repo: str):
        r = self._repo(owner_repo)
        return {"stars": r["stars"], "forks": r["stars"] // 10, "watchers": r["stars"], "open_issues": 10,
                "open_prs": 5, "size_kb": 1000, "created_at": "2011-01-26", "updated_at": "2026-12-01",
                "pushed_at": "2026-12-01"}

    def get_contributors(self, owner_repo: str, limit: int = 10):
        self._repo(owner_repo)
        return {"contributors": [{"username": f"user{i}", "contributions": 100 - i} for i in range(min(limit, 10))]}

    def get_language_breakdown(self, owner_repo: str):
        self._repo(owner_repo)
        return {"languages": {"Python": 90.0, "Shell": 10.0}}

    def get_topics(self, owner_repo: str):
        return {"topics": self._repo(owner_repo)["topics"]}

    def get_license(self, owner_repo: str):
        return {"license": self._repo(owner_repo)["license"]}

    def get_releases(self, owner_repo: str, limit: int = 5):
        return {"releases": self._repo(owner_repo)["releases"][:limit]}

    def get_default_branch_protection(self, owner_repo: str):
        self._repo(owner_repo)
        return {"protected": "unknown", "details": None}

    def get_commit_activity(self, owner_repo: str):
        self._repo(owner_repo)
        return {"weekly_commits": [5] * 52, "total_last_year": 260}

    def get_network_info(self, owner_repo: str, limit: int = 10):
        self._repo(owner_repo)
        return {"forks": [{"owner": f"fork{i}", "stars": 1, "url": ""} for i in range(limit)]}

    def generate_repo_summary(self, owner_repo: str):
        validate_owner_repo(owner_repo)
        r = REPOS.get(owner_repo)
        return {"stats": r and self.get_repo_stats(owner_repo), "contributors": [], "languages": {},
                "topics": r["topics"] if r else [], "license": r and r["license"], "latest_release": None,
                "readme_excerpt": ""}

    def list_open_issues(self, owner_repo: str, label: Optional[str] = None):
        self._repo(owner_repo)
        return {"issues": [{"number": 1, "title": "x", "labels": [label] if label else [], "created_at": ""}]}

    def list_pull_requests(self, owner_repo: str):
        self._repo(owner_repo)
        return {"prs": [{"number": 2, "title": "y", "author": "z", "checks_status": "failing"}]}

    def get_pr_diff(self, owner_repo: str, pr_number: int):
        self._repo(owner_repo)
        if int(pr_number) > 100000:
            raise LookupError(f"could not find pull request {pr_number}")
        return {"diff_text": "+ change", "files_changed": 1}

    # ------------------------------------------------------------ local git tools
    def clone_repo(self, owner_repo: str):
        validate_owner_repo(owner_repo)
        if owner_repo not in REPOS:
            raise RuntimeError(f"git clone failed: repository '{owner_repo}' not found")
        name = owner_repo.replace("/", "__")
        existed = name in self.cloned
        self.cloned.setdefault(name, {"branch": REPOS[owner_repo]["default"]})
        return {"repo_path": str(WORKSPACE_ROOT / name), "already_existed": existed}

    def pull_latest(self, repo_path: str):
        self._local(repo_path)
        return {"success": True, "output": "Already up to date."}

    def list_branches(self, repo_path: str):
        name, repo = self._local(repo_path)
        current = self.cloned[name]["branch"]
        return {"branches": [repo["default"]] + [f"remotes/origin/{b}" for b in repo["branches"]],
                "current": current}

    def checkout_branch(self, repo_path: str, branch: str, create_new: bool = False):
        name, repo = self._local(repo_path)
        validate_branch(branch)
        if create_new:
            if branch in repo["branches"]:
                return {"success": False, "message": f"fatal: a branch named '{branch}' already exists"}
            repo["branches"].append(branch)
        elif branch not in repo["branches"]:
            return {"success": False, "message": f"error: pathspec '{branch}' did not match any file(s) known to git"}
        self.cloned[name]["branch"] = branch
        return {"success": True, "message": f"Switched to branch '{branch}'"}

    def list_commits(self, repo_path: str, n: int = 10):
        self._local(repo_path)
        n = max(1, min(int(n), 100))
        return {"commits": [{"hash": "a" * 40, "author": "x", "date": "2026-01-01", "message": "m"}] * min(n, 3)}

    def get_file_history(self, repo_path: str, filepath: str):
        name, repo = self._local(repo_path)
        resolve_file_in_repo(repo_path, filepath)
        return {"commits": [{"hash": "b" * 40}] if filepath in repo["files"] else []}

    def get_status(self, repo_path: str):
        self._local(repo_path)
        return {"staged": [], "unstaged": [], "untracked": []}

    def get_diff(self, repo_path: str, base: Optional[str] = None, head: Optional[str] = None):
        name, repo = self._local(repo_path)
        if (base is None) != (head is None):
            raise ValueError("give both base and head, or neither")
        for ref in (base, head):
            if ref is not None:
                self._ref(repo, ref)
        return {"diff_text": "" if base == head else "+ change", "files_changed": 0 if base == head else 1}

    def compare_branches(self, repo_path: str, branch_a: str, branch_b: str):
        name, repo = self._local(repo_path)
        for ref in (branch_a, branch_b):
            self._ref(repo, ref)
        return {"ahead": 0 if branch_a == branch_b else 1, "behind": 0}
