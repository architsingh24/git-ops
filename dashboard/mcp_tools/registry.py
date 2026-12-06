"""
The 25 MCP tools the chatbot can use.

Each entry points at the real tool function in src/github_ops_mcp/tools/ and
describes its parameters. The chatbot shows this list to AI models so they
know which tools exist and how to call them.
"""

from typing import Any, Dict

from github_ops_mcp.tools import (
    branches,
    comparison,
    discovery,
    issues_prs,
    repo_stats,
    repo_stats_ext,
    repo_summary,
    setup,
)

TOOL_REGISTRY: Dict[str, Dict[str, Any]] = {
    # Discovery
    "search_repos": {
        "fn": discovery.search_repos,
        "category": "Discovery",
        "desc": "Search GitHub repositories by query keyword with result limit.",
        "params": {"query": {"type": "string", "desc": "Search query keyword", "required": True}, "limit": {"type": "integer", "desc": "Max results (1-30)", "default": 5}, "sort": {"type": "string", "desc": "best-match, stars, forks or updated", "default": "best-match"}},
        "sample": "Search for repositories about MCP servers"
    },
    "get_repo_info": {
        "fn": discovery.get_repo_info,
        "category": "Discovery",
        "desc": "Get metadata for a GitHub repository (description, stars, owner, default branch).",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Get info on vercel/next.js"
    },
    "summarize_readme": {
        "fn": discovery.summarize_readme,
        "category": "Discovery",
        "desc": "Fetch and summarize the README file of a repository.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Read the README of fastapi/fastapi"
    },

    # Repo Stats (MVP)
    "get_repo_stats": {
        "fn": repo_stats.get_repo_stats,
        "category": "Stats",
        "desc": "Get stars, forks, watchers, open issues, and open PR count.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "What are the stats for facebook/react?"
    },
    "get_contributors": {
        "fn": repo_stats.get_contributors,
        "category": "Stats",
        "desc": "Get list of top contributors with commit counts.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}, "limit": {"type": "integer", "desc": "Max contributors", "default": 10}},
        "sample": "Who are the top contributors of torvalds/linux?"
    },
    "get_language_breakdown": {
        "fn": repo_stats.get_language_breakdown,
        "category": "Stats",
        "desc": "Get programming languages used with byte counts and percentages.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "What languages are used in django/django?"
    },
    "get_topics": {
        "fn": repo_stats.get_topics,
        "category": "Stats",
        "desc": "Get repository topic tags.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "What topics are tagged on openai/whisper?"
    },
    "get_license": {
        "fn": repo_stats.get_license,
        "category": "Stats",
        "desc": "Get repository open-source license information.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "What license does kubernetes/kubernetes have?"
    },
    "get_releases": {
        "fn": repo_stats.get_releases,
        "category": "Stats",
        "desc": "Get recent release tags, names, and publish dates.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}, "limit": {"type": "integer", "desc": "Max releases", "default": 5}},
        "sample": "Show recent releases for golang/go"
    },

    # Stretch Stats
    "get_default_branch_protection": {
        "fn": repo_stats_ext.get_default_branch_protection,
        "category": "Advanced Stats",
        "desc": "Check branch protection rules on default branch.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Is the default branch protected on modelcontextprotocol/python-sdk?"
    },
    "get_commit_activity": {
        "fn": repo_stats_ext.get_commit_activity,
        "category": "Advanced Stats",
        "desc": "Get weekly commit activity over the past year.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Get commit activity for microsoft/vscode"
    },
    "get_network_info": {
        "fn": repo_stats_ext.get_network_info,
        "category": "Advanced Stats",
        "desc": "Get fork network information (subscribers, forks, network count).",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Get network info for rust-lang/rust"
    },

    # Composite Super Tool
    "generate_repo_summary": {
        "fn": repo_summary.generate_repo_summary,
        "category": "Summary",
        "desc": "Comprehensive 360-degree briefing: aggregates stats, contributors, languages, topics, license, latest release, and README in one call.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Give me a full summary of anthropics/anthropic-sdk-python"
    },

    # Setup
    "clone_repo": {
        "fn": setup.clone_repo,
        "category": "Workspace & Setup",
        "desc": "Clone a GitHub repository into the sandboxed workspace.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Clone octocat/Hello-World"
    },
    "pull_latest": {
        "fn": setup.pull_latest,
        "category": "Workspace & Setup",
        "desc": "Pull the latest changes for an already cloned repository in workspace.",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}},
        "sample": "Pull latest changes for octocat__Hello-World"
    },

    # Branches & History
    "list_branches": {
        "fn": branches.list_branches,
        "category": "Branches & Commits",
        "desc": "List local and remote branches for a cloned repo.",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}},
        "sample": "List branches for octocat__Hello-World"
    },
    "checkout_branch": {
        "fn": branches.checkout_branch,
        "category": "Branches & Commits",
        "desc": "Switch to an existing branch or create a new branch.",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}, "branch": {"type": "string", "desc": "Branch name", "required": True}, "create_new": {"type": "boolean", "desc": "Create branch if not exists", "default": False}},
        "sample": "Checkout main branch in octocat__Hello-World"
    },
    "list_commits": {
        "fn": branches.list_commits,
        "category": "Branches & Commits",
        "desc": "List recent commits with sha, author, date, and commit message.",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}, "n": {"type": "integer", "desc": "Number of commits (1-100)", "default": 10}},
        "sample": "Show the last 5 commits of octocat__Hello-World"
    },
    "get_file_history": {
        "fn": branches.get_file_history,
        "category": "Branches & Commits",
        "desc": "Get commit history for a specific file in a cloned repo.",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}, "filepath": {"type": "string", "desc": "Relative path to file", "required": True}},
        "sample": "Get commit history of README in octocat__Hello-World"
    },

    # Comparison & Diffs
    "get_status": {
        "fn": comparison.get_status,
        "category": "Comparison & Diffs",
        "desc": "Get working tree status (branch, tracking, modified, untracked files).",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}},
        "sample": "Check git status for octocat__Hello-World"
    },
    "get_diff": {
        "fn": comparison.get_diff,
        "category": "Comparison & Diffs",
        "desc": "Get git diff between two branches/commits, or uncommitted changes vs HEAD when base and head are omitted.",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}, "base": {"type": "string", "desc": "Optional base branch/commit"}, "head": {"type": "string", "desc": "Optional head branch/commit"}},
        "sample": "Show git diff for octocat__Hello-World"
    },
    "compare_branches": {
        "fn": comparison.compare_branches,
        "category": "Comparison & Diffs",
        "desc": "Compare two branches (commits ahead/behind and file diff summary).",
        "params": {"repo_path": {"type": "string", "desc": "Repo directory name inside workspace", "required": True}, "branch_a": {"type": "string", "desc": "First branch", "required": True}, "branch_b": {"type": "string", "desc": "Second branch", "required": True}},
        "sample": "Compare main and dev branches in octocat__Hello-World"
    },

    # Issues & PRs
    "list_open_issues": {
        "fn": issues_prs.list_open_issues,
        "category": "Issues & PRs",
        "desc": "List open issues on a GitHub repo, optionally filtered by label.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}, "label": {"type": "string", "desc": "Optional label filter"}},
        "sample": "Show open bug issues on facebook/react"
    },
    "list_pull_requests": {
        "fn": issues_prs.list_pull_requests,
        "category": "Issues & PRs",
        "desc": "List open pull requests on a GitHub repo.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}},
        "sample": "Show recent open PRs on vercel/next.js"
    },
    "get_pr_diff": {
        "fn": issues_prs.get_pr_diff,
        "category": "Issues & PRs",
        "desc": "Get the code diff for a specific pull request number.",
        "params": {"owner_repo": {"type": "string", "desc": "Repository in owner/repo format", "required": True}, "pr_number": {"type": "integer", "desc": "Pull request number", "required": True}},
        "sample": "Show diff for PR #100 on modelcontextprotocol/python-sdk"
    },
}
