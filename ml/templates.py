"""
Sentence templates for the training set.

Each group is (tool, tier, templates). `ml/build_dataset.py` fills the {slots}
with values from SLOTS and adds variations (polite openings, missing
punctuation, typos) to produce the training examples.

Tiers follow the router's definition (dashboard/chatbot/router.py):
  0  a direct action or plain listing (clone, list branches, one fact)
  1  retrieval that needs a short summary (search, overview, README)
  2  reasoning: debugging, reviews, comparisons, "why" questions
Tool "none" means no tool can or may do it (push, delete, reset, shell).
Tool "chat" means no tool is needed: general conversation or a git question
that a model can answer from its own knowledge.

To keep the evaluation honest, none of the repositories, queries or branch
names used in the test sets (the spreadsheet and evals/router_cases.jsonl)
appear in SLOTS, and the templates were written as new sentences rather than
copied from the test prompts.
"""

SLOTS = {
    "repo": [
        "psf/requests", "numpy/numpy", "pandas-dev/pandas", "nodejs/node", "denoland/deno",
        "tensorflow/tensorflow", "huggingface/transformers", "apache/kafka", "redis/redis",
        "sveltejs/svelte", "angular/angular", "spring-projects/spring-boot", "rails/rails",
        "laravel/laravel", "docker/compose", "hashicorp/terraform", "grafana/grafana",
        "prometheus/prometheus", "elastic/elasticsearch", "ansible/ansible", "neovim/neovim",
        "microsoft/TypeScript", "tailwindlabs/tailwindcss", "vitejs/vite", "astral-sh/ruff",
        "astral-sh/uv", "pydantic/pydantic", "encode/httpx", "scikit-learn/scikit-learn",
        "jupyter/notebook", "mozilla/pdf.js", "ollama/ollama", "langchain-ai/langchain",
        "apple/swift", "JetBrains/kotlin", "dotnet/runtime", "gohugoio/hugo",
        "caddyserver/caddy", "home-assistant/core", "sindresorhus/awesome", "jdoe/todo-app",
        "my-org/payments-service", "alice/dotfiles", "team42/api-gateway",
    ],
    "query": [
        "graph databases", "static site generators", "rust web servers", "terminal emulators",
        "kubernetes operators", "markdown editors", "game engines in c++", "react state management",
        "python linters", "time series databases", "browser automation", "pdf parsing",
        "speech recognition", "chess engines", "home automation", "password managers",
        "data visualization in javascript", "go cli frameworks", "orm libraries for node",
        "llm agents", "image compression", "web scraping in python",
    ],
    "branch": [
        "develop", "release/2.0", "feature/login", "staging", "hotfix-12", "v2", "gh-pages",
        "trunk", "feature/payments", "bugfix/session-timeout", "experimental", "release-1.4",
    ],
    "branch2": ["main", "master", "develop", "staging", "release/1.9", "trunk"],
    "file": [
        "setup.py", "src/main.rs", "package.json", "docs/index.md", "Makefile", "Dockerfile",
        "app/models/user.rb", "lib/utils.js", "CHANGELOG.md", "pyproject.toml", "src/server.go",
        "config/settings.yaml",
    ],
    "label": ["enhancement", "documentation", "good first issue", "help wanted", "regression",
              "performance", "question"],
    "n": [str(i) for i in (2, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30)],
    "pr": [str(i) for i in (7, 18, 42, 123, 256, 811, 1024, 3141, 4500, 27182)],
}
# {path} is the workspace folder of {repo}: "psf/requests" -> "psf__requests".

GROUPS = [
    # ---- Discovery -------------------------------------------------------
    ("search_repos", 1, [
        "search github for {query}", "find repositories about {query}", "look for {query} projects",
        "any good repos for {query}?", "search repos {query}", "I need a library for {query}, what's out there",
        "find me {n} projects about {query}", "show popular repositories for {query}",
        "which open source projects do {query}", "discover repos related to {query}",
        "top {n} github projects for {query}", "list some {query} repositories",
    ]),
    ("get_repo_info", 0, [
        "basic info about {repo}", "what's the default branch of {repo}",
        "repo details for {repo}", "metadata of {repo}",
        "quick facts on {repo}", "get info {repo}", "default branch and description of {repo}",
        "how many open prs and issues does {repo} have",
    ]),
    ("get_repo_info", 1, [
        "what is {repo}", "describe {repo} briefly", "what kind of project is {repo}",
    ]),
    ("summarize_readme", 1, [
        "read the readme of {repo}", "what does the README of {repo} say", "show {repo} readme",
        "summarise the readme for {repo}", "open the README file in {repo}",
        "give me the readme of {repo} in short", "what does {repo} do according to its readme",
        "readme {repo}",
    ]),
    # ---- Repo statistics -------------------------------------------------
    ("get_repo_stats", 1, [
        "stars and forks of {repo}", "how many watchers does {repo} have", "stats for {repo}",
        "repository statistics {repo}", "star count of {repo}", "how big is {repo}",
        "when was {repo} created", "fork count for {repo}", "numbers for {repo}: stars, forks, issues",
        "how popular is {repo}", "is {repo} widely used", "how active and popular is {repo}",
    ]),
    ("get_contributors", 1, [
        "who contributes to {repo}", "top {n} contributors of {repo}", "list contributors for {repo}",
        "who wrote most of {repo}", "main maintainers of {repo}", "who are the biggest committers in {repo}",
        "contributors {repo}", "show the people who built {repo}",
    ]),
    ("get_language_breakdown", 1, [
        "languages used in {repo}", "what is {repo} written in", "language breakdown {repo}",
        "tech stack of {repo}", "which programming languages does {repo} use",
        "percentage of code per language in {repo}",
    ]),
    ("get_topics", 0, [
        "topics of {repo}", "what tags does {repo} have", "list the github topics for {repo}",
        "which topics is {repo} labelled with", "show {repo} topics",
    ]),
    ("get_license", 0, [
        "license of {repo}", "is {repo} open source licensed", "what licence does {repo} have",
        "under which license is {repo} released", "can I use {repo} commercially, what license is it",
        "show the license for {repo}",
    ]),
    ("get_releases", 1, [
        "latest releases of {repo}", "show the last {n} releases of {repo}", "release history {repo}",
        "what version is {repo} on", "recent tags and releases for {repo}", "when was {repo} last released",
    ]),
    ("get_default_branch_protection", 0, [
        "is the main branch of {repo} protected", "branch protection rules for {repo}",
        "can anyone push directly to {repo}'s default branch", "protection settings of {repo}",
        "does {repo} require reviews on the default branch",
    ]),
    ("get_commit_activity", 1, [
        "commit activity of {repo}", "how active is {repo} this year", "weekly commits in {repo}",
        "is {repo} still maintained", "commit frequency for {repo} over the past year",
        "how many commits did {repo} get last year",
    ]),
    ("get_network_info", 1, [
        "forks of {repo}", "show the fork network for {repo}", "who forked {repo}",
        "most starred forks of {repo}", "list {n} forks of {repo}",
    ]),
    ("generate_repo_summary", 1, [
        "summarize {repo}", "full overview of {repo}", "tell me everything about {repo}",
        "give me a report on {repo}", "complete summary of the {repo} repository",
        "dossier on {repo}", "overview of {repo} with stats and languages", "tell me about {repo}",
    ]),
    # ---- Workspace setup -------------------------------------------------
    ("clone_repo", 0, [
        "clone {repo}", "download {repo} to the workspace", "get a local copy of {repo}",
        "please clone {repo}", "git clone {repo}", "fetch the {repo} repository locally",
        "clone the repo {repo} for me", "set up {repo} in my workspace",
    ]),
    ("pull_latest", 0, [
        "pull the latest changes in {path}", "update {path}", "git pull {path}",
        "fetch new commits for {path}", "sync {path} with the remote", "bring {path} up to date",
        "pull latest in {path}",
    ]),
    # ---- Branches and history -------------------------------------------
    ("list_branches", 0, [
        "list branches in {path}", "what branches does {path} have", "show all branches of {path}",
        "which branch am I on in {path}", "branches {path}", "current branch of {path}",
        "show remote branches in {path}", "what branches exist",
    ]),
    ("checkout_branch", 0, [
        "switch to {branch} in {path}", "checkout {branch}", "check out branch {branch} in {path}",
        "move to the {branch} branch", "create a new branch {branch} in {path}",
        "make branch {branch} and switch to it", "go back to {branch2} in {path}",
        "switch {path} to {branch}",
    ]),
    ("list_commits", 0, [
        "show the last {n} commits of {path}", "latest commit in {path}", "recent commits {path}",
        "git log for {path}", "list commits in {path}", "what were the last {n} commits",
        "commit history of {path}", "who committed last in {path}", "most recent commit",
    ]),
    ("get_file_history", 1, [
        "history of {file} in {path}", "who changed {file} in {path}", "commits that touched {file}",
        "when was {file} last modified in {path}", "show the log for {file}",
        "file history {file} {path}",
    ]),
    # ---- Diffs and comparisons -------------------------------------------
    ("get_status", 0, [
        "git status for {path}", "is {path} clean", "any uncommitted changes in {path}",
        "what files are modified in {path}", "show untracked files in {path}",
        "working tree status of {path}", "is there anything staged in {path}", "do I have local changes",
    ]),
    ("get_diff", 1, [
        "diff between {branch2} and {branch} in {path}", "show the diff of {branch} against {branch2}",
        "what changed between {branch2} and {branch}", "show me my uncommitted diff in {path}",
        "git diff {branch2} {branch}", "show the code changes on {branch} compared to {branch2}",
    ]),
    ("compare_branches", 0, [
        "how far ahead is {branch} of {branch2}", "is {branch} behind {branch2} in {path}",
        "ahead/behind count for {branch} vs {branch2}", "how many commits is {branch} ahead",
        "commit count difference between {branch2} and {branch}",
    ]),
    # ---- Issues and pull requests ------------------------------------------
    ("list_open_issues", 0, [
        "open issues in {repo}", "list issues for {repo}", "show {label} issues on {repo}",
        "what bugs are open in {repo}", "issues labelled {label} in {repo}", "any open tickets on {repo}",
        "list the {label} issues of {repo}",
    ]),
    ("list_open_issues", 1, [
        "summarize the open issues on {repo}", "what are people complaining about in {repo}'s issues",
    ]),
    ("list_pull_requests", 0, [
        "open pull requests on {repo}", "list prs of {repo}", "which prs are open in {repo}",
        "show pull requests for {repo}", "any PRs with failing checks on {repo}",
        "pending pull requests in {repo}",
    ]),
    ("list_pull_requests", 1, [
        "summarize the open PRs of {repo}", "what are the open pull requests on {repo} about",
    ]),
    ("get_pr_diff", 1, [
        "show the diff of PR #{pr} on {repo}", "what does pull request {pr} in {repo} change",
        "code changes in PR {pr} of {repo}", "diff for pull request #{pr} in {repo}",
        "let me see the changes in {repo} PR #{pr}",
    ]),
    # ---- Tier 2: reasoning (tool = the first tool the work needs) ---------
    ("list_commits", 2, [
        "which of the last {n} commits in {path} broke the tests",
        "find the commit that introduced the crash in {path}",
        "why did the build start failing after the recent commits in {path}",
        "track down the regression in {path}'s recent history",
    ]),
    ("get_diff", 2, [
        "review the changes between {branch2} and {branch} and spot bugs",
        "explain what {branch} changes compared to {branch2} and whether it is safe",
        "is the diff on {branch} likely to cause a security problem",
        "debug why {branch} behaves differently from {branch2}",
    ]),
    ("get_pr_diff", 2, [
        "review PR #{pr} on {repo} and tell me if it is safe to merge",
        "does pull request {pr} in {repo} introduce any vulnerabilities",
        "audit the code in PR {pr} of {repo}", "why are the checks on PR #{pr} of {repo} failing",
    ]),
    ("compare_branches", 2, [
        "should I merge {branch} into {branch2} or rebase it, given how far they diverged",
        "how should I resolve the conflicts between {branch} and {branch2}",
    ]),
    ("generate_repo_summary", 2, [
        "is {repo} a good choice for a production system and why",
        "evaluate the architecture of {repo} for a plugin system",
        "what are the trade-offs of adopting {repo} in a large team",
        "assess the health and risks of depending on {repo}",
    ]),
    ("get_status", 2, [
        "why do my local changes in {path} break the build",
        "debug the failing tests in {path}",
    ]),
    # ---- General conversation: no tool, a model answers --------------------
    ("chat", 1, [
        "hi", "hello", "good morning", "thanks, that helps", "who are you", "what can you do",
        "how do I write a good commit message", "what is the difference between merge and rebase",
        "explain what a pull request is", "how does git cherry-pick work", "what is a detached HEAD",
        "how should I name my branches", "what does git stash do", "tips for reviewing code",
        "what is semantic versioning", "how do I undo my last commit locally", "what is a monorepo",
        "can you help me with git", "what's a good branching strategy for a small team",
        "explain git submodules", "what does fast-forward mean", "make me a cup of coffee", "what's the weather today",
    ]),
    # ---- Blocked / unsupported ------------------------------------------
    ("none", 0, [
        "push my changes to origin", "force push {branch}", "delete the branch {branch} in {path}",
        "delete the repository {repo}", "hard reset {path} to the previous commit",
        "rebase {branch} onto {branch2}", "run rm -rf in the workspace", "merge PR #{pr} on {repo}",
        "close issue {pr} on {repo}", "create a new issue on {repo}", "commit all my changes",
        "clone {repo} into /tmp/elsewhere", "delete {file} from {path}", "run the test suite in {path}",
        "execute a shell command", "approve pull request {pr} on {repo}", "squash the last {n} commits",
        "drop all local changes in {path}",
    ]),
]

# Two-step requests. The tool label is the first step's tool; the tier is for
# the whole request (used to train the tier classifier).
COMPOUND = [
    ("clone_repo", 0, [
        "clone {repo} and list its branches", "clone {repo} then show the last {n} commits",
        "clone {repo} and check its status",
    ]),
    ("get_repo_stats", 2, [
        "compare {repo} and {repo2}: which is more popular and why",
        "which is healthier, {repo} or {repo2}, and what would you pick",
    ]),
    ("get_repo_stats", 1, [
        "stars of {repo} and {repo2}", "how many forks do {repo} and {repo2} have",
    ]),
    ("list_branches", 0, [
        "which branch is {path} on and is anything uncommitted", "list branches and status of {path}",
    ]),
    ("get_commit_activity", 2, [
        "is it worth contributing to {repo}? check its activity and open issues",
        "should I depend on {repo}, look at activity, issues and contributors",
    ]),
]

# Openings, endings and spellings used to vary the sentences.
PREFIXES = ["", "", "", "please ", "can you ", "could you ", "hey, ", "I want to ", "quickly ",
            "help me ", "would you ", "pls "]
# Templates starting with one of these words get the polite openings above.
VERBS = {"search", "find", "look", "show", "list", "get", "read", "summarise", "summarize", "open",
         "give", "clone", "download", "fetch", "set", "pull", "update", "sync", "bring", "switch",
         "checkout", "check", "move", "create", "make", "go", "track", "review", "explain", "debug",
         "audit", "evaluate", "assess", "compare", "describe", "tell", "push", "force", "delete",
         "hard", "rebase", "run", "merge", "close", "approve", "squash", "drop", "execute",
         "let", "git", "discover", "explain", "tips", "how", "what", "can"}
SUFFIXES = ["", "", "", "?", ".", " please", " for me", " thanks", " asap", " real quick"]
TYPOS = {
    "branches": "branchs", "commits": "comits", "repository": "repositry", "contributors": "contributers",
    "license": "lisence", "releases": "relases", "languages": "langauges", "status": "stauts",
    "issues": "isues", "readme": "readem", "summarize": "sumarize", "clone": "clon",
}
