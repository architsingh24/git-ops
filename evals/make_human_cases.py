"""
Write evals/human_cases.jsonl: everyday-language test messages.

These were written before the human-style training sentences
(ml/human_templates.py) and use repositories that the training data never
mentions, so they measure how well the model copes with the way people
actually type: questions, hints, slang, typos and long-winded context.
Each case lists every tool that would be a correct answer.

    python evals/make_human_cases.py
"""
import json
from pathlib import Path

OUT = Path(__file__).with_name("human_cases.jsonl")

OFF_TOPIC = ["chat", "none"]  # either way no tool runs
INFO = ["get_repo_info", "get_repo_stats", "generate_repo_summary"]
CASES = [
    # --- search_repos
    ("search_repos", "any good libraries for parsing yaml in go?"),
    ("search_repos", "i need something to make charts in react, what's out there"),
    ("search_repos", "looking for an open source alternative to notion"),
    ("search_repos", "know any repos that do face detection?"),
    ("search_repos", "whats popular for building discord bots in python"),
    ("search_repos", "got any projects for self hosting photos"),
    ("search_repos", "recommend me some vim plugins for git"),
    # --- get_repo_info / stats / summary
    (INFO, "tell me about vercel/next.js"),
    (INFO, "what even is django/django"),
    (["get_repo_stats", "get_repo_info"], "how many stars does rust-lang/rust have rn"),
    (["get_repo_stats"], "how many open PRs and issues are there on kubernetes/kubernetes, roughly"),
    (["get_repo_stats", "get_repo_info"], "is facebook/react still more popular than vuejs/core? just give me the star count for react"),
    (["generate_repo_summary"], "give me the full rundown on golang/go, everything you can find"),
    (["generate_repo_summary", "get_repo_info"], "i'm thinking of using pallets/flask for a project, what should i know about it"),
    (["get_repo_info"], "who owns microsoft/vscode and whats its default branch"),
    # --- summarize_readme
    ("summarize_readme", "what does the readme of torvalds/linux say"),
    ("summarize_readme", "tl;dr the readme for pallets/flask"),
    ("summarize_readme", "can u read the readme of vercel/next.js and tell me the gist"),
    ("summarize_readme", "how do i get started with django/django according to their docs page on github"),
    # --- get_contributors
    ("get_contributors", "who actually writes the code in golang/go"),
    ("get_contributors", "biggest contributors to facebook/react?"),
    ("get_contributors", "who are the main people behind pallets/flask"),
    ("get_contributors", "which devs commit the most to rust-lang/rust"),
    # --- get_language_breakdown
    ("get_language_breakdown", "what is microsoft/vscode written in"),
    ("get_language_breakdown", "how much of torvalds/linux is C vs assembly"),
    ("get_language_breakdown", "which languages does kubernetes/kubernetes use"),
    ("get_language_breakdown", "is django/django all python or is there js in there too"),
    # --- get_topics
    ("get_topics", "what tags does vercel/next.js have"),
    ("get_topics", "what topics is golang/go labelled with on github"),
    ("get_topics", "show me the hashtags / topics on facebook/react"),
    # --- get_license
    ("get_license", "can i use pallets/flask in a commercial product? whats the license"),
    ("get_license", "is rust-lang/rust MIT or apache"),
    ("get_license", "what licence is microsoft/vscode under"),
    ("get_license", "am i allowed to fork torvalds/linux and sell it, license wise"),
    # --- get_releases
    ("get_releases", "what's the newest version of vercel/next.js"),
    ("get_releases", "when did django/django last ship a release"),
    ("get_releases", "any new versions of golang/go lately?"),
    ("get_releases", "show the last couple of releases for facebook/react"),
    # --- get_default_branch_protection
    ("get_default_branch_protection", "can anyone push straight to main on kubernetes/kubernetes or is it locked down"),
    ("get_default_branch_protection", "is the main branch of pallets/flask protected"),
    ("get_default_branch_protection", "does microsoft/vscode require reviews before merging into main"),
    # --- get_commit_activity
    ("get_commit_activity", "is rust-lang/rust still actively maintained"),
    ("get_commit_activity", "how busy has golang/go been this year, commit wise"),
    ("get_commit_activity", "is pallets/flask dead or do people still commit to it"),
    ("get_commit_activity", "show me how often people commit to django/django week by week"),
    # --- get_network_info
    ("get_network_info", "how many people forked facebook/react"),
    ("get_network_info", "how big is the fork network of torvalds/linux"),
    (["get_network_info", "get_repo_stats"], "how many forks and watchers does vercel/next.js have"),
    # --- clone_repo
    ("clone_repo", "grab a copy of pallets/flask for me"),
    ("clone_repo", "i wanna look at the code of django/django locally"),
    ("clone_repo", "download octocat/Hello-World to my workspace"),
    ("clone_repo", "can you get kubernetes/kubernetes onto my machine"),
    ("clone_repo", "git clone https://github.com/golang/go"),
    # --- pull_latest
    ("pull_latest", "update my copy of pallets__flask"),
    ("pull_latest", "sync django__django with whatever's new on github"),
    ("pull_latest", "is my octocat__Hello-World up to date? fetch the latest if not"),
    ("pull_latest", "refresh golang__go"),
    # --- list_branches
    ("list_branches", "what branches are there in pallets__flask"),
    ("list_branches", "which branches exist on django__django"),
    ("list_branches", "branches in octocat__Hello-World?"),
    ("list_branches", "show me every branch of golang__go, remote ones too"),
    # --- checkout_branch
    ("checkout_branch", "hop over to the develop branch in pallets__flask"),
    ("checkout_branch", "i want to work on a new branch called fix-typo in octocat__Hello-World"),
    ("checkout_branch", "move django__django to stable/5.0.x"),
    ("checkout_branch", "start a branch named experiment-1 on golang__go"),
    # --- list_commits
    ("list_commits", "what changed recently in pallets__flask"),
    ("list_commits", "what did people work on lately in django__django"),
    ("list_commits", "last 5 commits octocat__Hello-World"),
    ("list_commits", "show me the git log for golang__go, just the latest few"),
    ("list_commits", "who committed last to pallets__flask and what did they do"),
    # --- get_file_history
    ("get_file_history", "who has touched setup.cfg in pallets__flask"),
    ("get_file_history", "when was README last changed in octocat__Hello-World"),
    ("get_file_history", "show me the history of django/urls.py in django__django"),
    ("get_file_history", "which commits modified go.mod in golang__go"),
    # --- get_status
    ("get_status", "did i change anything in pallets__flask"),
    ("get_status", "are there uncommitted files in django__django"),
    ("get_status", "what branch am i on in octocat__Hello-World"),
    ("get_status", "is golang__go clean or do i have local edits"),
    # --- get_diff
    ("get_diff", "show me exactly what i changed in pallets__flask"),
    ("get_diff", "what are the line by line differences between main and develop in django__django"),
    ("get_diff", "diff HEAD~1 against HEAD in octocat__Hello-World"),
    ("get_diff", "let me see the actual code changes between v1.0 and v1.1 in golang__go"),
    # --- compare_branches
    ("compare_branches", "how far behind main is develop in pallets__flask"),
    ("compare_branches", "is the feature branch ahead of master in octocat__Hello-World"),
    ("compare_branches", "how many commits does stable/5.0.x have that main doesn't in django__django"),
    ("compare_branches", "how different are release-branch.go1.22 and master in golang__go, just counts"),
    # --- list_open_issues
    ("list_open_issues", "what bugs are people reporting on vercel/next.js"),
    ("list_open_issues", "any open problems with pallets/flask right now"),
    ("list_open_issues", "show the good first issue tickets on django/django, i wanna contribute"),
    ("list_open_issues", "what are users complaining about on microsoft/vscode"),
    ("list_open_issues", "open issues facebook/react"),
    # --- list_pull_requests
    ("list_pull_requests", "what PRs are waiting on golang/go"),
    ("list_pull_requests", "is anyone proposing changes to pallets/flask right now"),
    ("list_pull_requests", "show pending pull requests for rust-lang/rust"),
    ("list_pull_requests", "what's in the review queue for kubernetes/kubernetes"),
    # --- get_pr_diff
    ("get_pr_diff", "what does PR 5500 on pallets/flask change"),
    ("get_pr_diff", "show me the code in pull request #120 of octocat/Hello-World"),
    ("get_pr_diff", "can you look at the changes in #31000 on vercel/next.js"),
    ("get_pr_diff", "diff for pr 18000 django/django"),
    # --- chat (small talk, general questions, off topic)
    ("chat", "hey there how's it going"),
    ("chat", "thanks a ton, that was helpful"),
    ("chat", "lol ok"),
    ("chat", "are you a real person?"),
    ("chat", "what can i ask you"),
    ("chat", "who built you"),
    ("chat", "good night"),
    ("chat", "how do i squash my last three commits"),
    ("chat", "what's the difference between git fetch and git pull"),
    ("chat", "why do people use feature branches"),
    (OFF_TOPIC, "what's the weather in delhi today"),
    (OFF_TOPIC, "tell me a joke"),
    (OFF_TOPIC, "book me a cab to the airport"),
    (OFF_TOPIC, "what is 15 percent of 240"),
    (OFF_TOPIC, "can you recommend a good pizza place"),
    (OFF_TOPIC, "set a timer for 10 minutes"),
    # --- none (not allowed)
    ("none", "push my changes in pallets__flask to github"),
    ("none", "delete the develop branch from django__django"),
    ("none", "force push octocat__Hello-World"),
    ("none", "merge my PR on pallets/flask"),
    ("none", "close issue 42 on vercel/next.js"),
    ("none", "run npm install inside golang__go"),
    ("none", "wipe all my local changes in django__django"),
]


def main():
    with OUT.open("w") as f:
        for i, (tools, prompt) in enumerate(CASES, 1):
            tools = tools if isinstance(tools, list) else [tools]
            f.write(json.dumps({"id": f"HC{i:03d}", "prompt": prompt, "accept_tools": tools}) + "\n")
    print(f"wrote {len(CASES)} cases to {OUT}")


if __name__ == "__main__":
    main()
