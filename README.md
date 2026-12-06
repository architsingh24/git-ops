# 🚀 GitHub Ops MCP & AI Command Dashboard

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-1.x%20FastMCP-indigo.svg)](https://modelcontextprotocol.io/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Dashboard-009688.svg)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A **Model Context Protocol (MCP)** server and a **web chat dashboard** that let AI assistants (Claude Desktop, Claude Code, or the built-in chatbot) search GitHub, clone repositories into a sandboxed workspace, run read-only `git` and `gh` inspections, and track token usage and estimated cost per message.

**New here?** Read [docs/GUIDE.md](docs/GUIDE.md): the whole project explained in simple words.

---

## 🌟 Key Highlights

- **25 MCP tools**: discovery, repo statistics, branches, commit history, diffs, issues and pull requests, plus `generate_repo_summary`, which combines several of them.
- **Web chat dashboard** (`http://127.0.0.1:8501`): sign in, chat about repositories, see which model answered and which tools it used.
- **Trained intent model**: picks the tool (25 tools, or "can't do that", or "just chat") and the tier for each message. Trained on 4,084 examples: command-style and everyday-language sentences, plus 1,308 real sentences from the public CLINC150 dataset. It combines word counting (TF-IDF) with a MiniLM sentence embedding so it understands everyday phrasing ("is X still alive?"): 90% of 122 everyday messages (old model: 80%), 99.6% of 5,500 non-GitHub sentences correctly left alone (old: 52%), and 90% of the 79 cases in `github_ops_mcp_test_dataset.xlsx` (keyword rules: 61%). When unsure it asks "did you mean…" instead of guessing. See [`ml/README.md`](ml/README.md).
- **Adaptive model routing**: every message is classified into a tier and answered by the cheapest suitable model you have a key for:
  - **Tier 0** – direct commands (clone, list branches, git status): the built-in **Smart Agent**, free, no API key.
  - **Tier 1** – lookups and summaries: a fast model (Groq GPT-OSS, Gemini Flash-Lite, GPT-6 Luna, Claude Haiku).
  - **Tier 2** – debugging, reviews, comparisons: a strong model (Claude Opus, GPT-4o, Gemini 3.8 Flash).
  - If a model fails, the next one is tried, ending with the Smart Agent. Ollama can be selected manually.
  - Measured on 50 labelled prompts: right tier 92% of the time, about 73% cheaper than always using the strongest model ([report](docs/reports/router_eval.md)).
- **Recursive harness** for multi-step requests: splits a request into steps (recursively), routes each step on its own (free local tool or a model for that step's tier), repairs failed tool calls (clones a missing repository, fixes a wrong branch name, retries timeouts) and writes the answer with one model call. End-to-end success on the 79 spreadsheet cases: 75% vs 61% without it ([report](docs/reports/ml_eval.md)).
- **Live progress**: the chat shows which model and tool are running while you wait.
- **Token and cost tracking** per model, using each provider's reported token counts.
- **Local account**: API keys and chat history are encrypted with your password and stored only on your machine.
- **Sandboxing**: clones live under `./workspace/<owner>__<repo>/`; path traversal and destructive commands (`push`, `reset --hard`, `rebase`, `clean`, `branch -D`, `gh repo delete`) are blocked.

---

## 🏗️ Architecture Overview

```mermaid
graph TD
    Client["AI Assistant / Client (Claude / Antigravity / Web Dashboard)"]
    Server["FastMCP Server (server.py)"]
    SafeCall["@safe_call Envelope (tools/__init__.py)"]
    
    subgraph Security Layer
        Validators["Input Sanitization (validators.py)"]
        Sandbox["Workspace Jail (sandbox.py)"]
        GitWrap["Git CLI Subprocess Whitelist (git_wrapper.py)"]
        GhWrap["GH CLI Subprocess Whitelist (gh_wrapper.py)"]
    end
    
    subgraph Execution & Target
        GitCLI["Local Git CLI"]
        GhCLI["GitHub CLI (gh)"]
        Workspace[("Isolated ./workspace/ Directory")]
        GitHub[("GitHub.com REST API")]
    end

    Client -->|stdio, or HTTP with a token| Server
    Server --> SafeCall
    SafeCall --> Validators
    Validators --> Sandbox
    Sandbox --> GitWrap & GhWrap
    GitWrap -->|subprocess shell=False| GitCLI
    GhWrap -->|subprocess shell=False| GhCLI
    GitCLI --> Workspace
    GhCLI --> GitHub
```

---

## 📋 Prerequisites

Ensure these tools are installed on your machine:

```bash
python3 --version       # Python 3.11 or newer
git --version           # Git 2.30+
gh --version            # GitHub CLI (https://cli.github.com/)
```

Authenticate GitHub CLI once (opens a browser):
```bash
gh auth login
gh auth status          # Verify logged in account
```

---

## ⚡ Quick Start

### 1. Installation

```bash
git clone https://github.com/NityaShukla25/github-ops-mcp.git
cd github-ops-mcp

# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install the MCP server and the dashboard
pip install --upgrade pip
pip install -e ".[dashboard]"      # add ,dev for the test tools: ".[dashboard,dev]"
```

### 2. Launch the AI Command Dashboard

Start the web dashboard with one command:
```bash
./run_dashboard.sh
```

Or manually:
```bash
.venv/bin/uvicorn dashboard.server:app --host 127.0.0.1 --port 8501 --reload
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501). The first visit asks you to create a local account. API keys are optional (the Smart Agent needs none); add them under **Settings**, and they are saved encrypted with your password.

To check that your saved keys work (makes a few small, paid API calls after asking):
```bash
.venv/bin/python scripts/check_models.py
```

### 3. Run the tests
```bash
pip install -e ".[dev]"
python -m pytest                      # no API keys or network needed
python evals/run_router_eval.py       # router accuracy and cost estimate
python evals/run_ml_eval.py           # trained model + recursive harness, end to end
```

To retrain the intent model: `pip install -e ".[ml]"`, then `python ml/build_dataset.py && python ml/train.py`.

---

## 🔌 Running with Desktop AI Clients

### Option A — Claude Desktop

Edit your Claude Desktop configuration:
- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

Add the server entry (update the path to your local repository directory):

```json
{
  "mcpServers": {
    "github-ops": {
      "command": "/ABSOLUTE/PATH/TO/github-ops-mcp/.venv/bin/python",
      "args": ["-m", "github_ops_mcp.server", "--stdio"],
      "env": {
        "WORKSPACE_ROOT": "/ABSOLUTE/PATH/TO/github-ops-mcp/workspace"
      }
    }
  }
}
```

*Restart Claude Desktop completely (`Cmd+Q` on macOS).* All 25 tools will be available directly in your chat!

### Option B — Claude Code

Run:
```bash
claude mcp add github-ops \
  /ABSOLUTE/PATH/TO/github-ops-mcp/.venv/bin/python \
  -- -m github_ops_mcp.server --stdio
```

### Option C — Local HTTP mode

For MCP clients that connect over HTTP. The server only listens on this
machine and requires a bearer token:
```bash
export GITHUB_OPS_MCP_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
.venv/bin/python -m github_ops_mcp.server --http --port 8000
```
Connect the client to `http://127.0.0.1:8000/mcp` with the header
`Authorization: Bearer $GITHUB_OPS_MCP_TOKEN`. Without the variable, a random
token is generated and printed at start.

The dashboard can also start this server (**Settings → Start**) and copy its
token (**Copy token**). It is not started automatically: the chat runs tools
directly and doesn't need it.

---

## 🧰 Available Tools (25)

Every tool returns a consistent JSON envelope: `{ "ok": bool, "data": ..., "error": ... }`.

### 1. Discovery
- `search_repos(query, limit=5)`: search GitHub repositories by keyword.
- `get_repo_info(owner_repo)`: description, stars, default branch, open issues/PRs, license.
- `summarize_readme(owner_repo)`: the README text (first 8,000 characters) for summarising.

### 2. Repo statistics
- `get_repo_stats(owner_repo)`: stars, forks, watchers, open issues and PRs, size, dates.
- `get_contributors(owner_repo, limit=10)`: top contributors by commit count.
- `get_language_breakdown(owner_repo)`: languages as percentages.
- `get_topics(owner_repo)`: repository topics.
- `get_license(owner_repo)`: license name.
- `get_releases(owner_repo, limit=5)`: recent releases with tags and dates.

### 3. Extended statistics
- `get_default_branch_protection(owner_repo)`: protection rules on the default branch (needs admin access, otherwise "unknown").
- `get_commit_activity(owner_repo)`: weekly commit counts for the last year.
- `get_network_info(owner_repo, limit=10)`: forks with owner and stars.

### 4. Combined summary
- `generate_repo_summary(owner_repo)`: stats, contributors, languages, topics, license, latest release and README in one call.

### 5. Workspace setup
- `clone_repo(owner_repo)`: clone into `./workspace/<owner>__<repo>/` (no-op if already there).
- `pull_latest(repo_path)`: pull new commits for a cloned repository.

### 6. Branches and history
- `list_branches(repo_path)`: local and remote branches, and the current one.
- `checkout_branch(repo_path, branch, create_new=False)`: switch to (or create) a branch.
- `list_commits(repo_path, n=10)`: the last `n` commits (at most 100).
- `get_file_history(repo_path, filepath)`: commits that touched one file.

### 7. Diffs and comparisons
- `get_status(repo_path)`: staged, unstaged and untracked files.
- `get_diff(repo_path, base=None, head=None)`: diff between two branches/commits, or uncommitted changes when both are omitted.
- `compare_branches(repo_path, branch_a, branch_b)`: how many commits each branch is ahead/behind.

### 8. Issues and pull requests
- `list_open_issues(owner_repo, label=None)`: open issues, optionally filtered by label.
- `list_pull_requests(owner_repo)`: open pull requests with their CI status.
- `get_pr_diff(owner_repo, pr_number)`: the diff of one pull request.

---

## 🛡️ Security & Guardrails

1. **Path Traversal Protection**: All local filesystem paths are validated against `WORKSPACE_ROOT`. Any relative paths or symlinks attempting to escape (e.g., `../../etc/passwd`) raise a `ValueError`.
2. **Strict Command Whitelist**: Shell execution uses `subprocess.run(shell=False)` with an immutable whitelist of allowed subcommands.
3. **Destructive Command Blocking**: Destructive commands (`push`, `push --force`, `reset --hard`, `rebase`, `clean -fd`, `branch -D`, `gh repo delete`) raise `PermissionError`.
4. **Safe names**: repository and branch names are validated; branch names can't start with `-` (git options) or contain `..`.
5. **GitHub credentials**: the tools use your existing `gh` CLI login; no GitHub token is stored by this project.
6. **Dashboard**: requires a local account; only accepts requests from its own page (other websites and DNS-rebinding are refused); API keys and chat history are encrypted with your password.
7. **MCP over HTTP**: bearer token required, local address only, other websites refused.

---

## 📁 Repository Layout

```
git_ops/
├── README.md                  # Project overview and quickstart
├── pyproject.toml             # Python package configuration
├── run_dashboard.sh           # One-click dashboard launcher
│
├── src/github_ops_mcp/        # 1. MCP SERVER: the 25 git/GitHub tools
│   ├── server.py              #    Registers the tools; entry point for Claude Desktop/Code
│   ├── config.py              #    Workspace path, timeouts, limits
│   ├── validators.py          #    Checks owner/repo and branch names
│   ├── sandbox.py             #    Keeps every path inside workspace/
│   ├── git_wrapper.py         #    Runs allowed git commands only
│   ├── gh_wrapper.py          #    Runs allowed gh commands only
│   └── tools/                 #    The tool functions, grouped by topic
│
├── dashboard/                 # 2. WEB DASHBOARD: chat UI + chatbot backend
│   ├── README.md              #    Guide to this folder and how a message flows
│   ├── server.py              #    Web server: pages and /api routes
│   ├── auth.py                #    Login and encrypted API-key storage
│   ├── conversations.py       #    Chat history, encrypted per account
│   ├── usage.py               #    Token and cost tracking
│   ├── chatbot/               #    How a message gets answered
│   │   ├── engine.py          #      Entry point: answer one message
│   │   ├── router.py          #      Picks tier + model, runs up to 3 tool rounds
│   │   ├── intent.py          #      Trained model: tool + tier for a message
│   │   ├── trained/           #      Its weights (intent_model.json, intent_embed.json)
│   │   ├── slots.py           #      Reads tool arguments from the text
│   │   ├── harness.py         #      Recursive harness: steps, per-step routing, self-healing
│   │   ├── models.py          #      Model list with tiers and prices
│   │   ├── providers.py       #      Talks to Anthropic / OpenAI / Gemini / Groq / Ollama
│   │   └── smart_agent.py     #      Free agent (no paid model)
│   ├── mcp_tools/             #    The chatbot's access to the MCP tools
│   │   ├── registry.py        #      List of the 25 tools and their parameters
│   │   └── runner.py          #      Runs a tool; starts/stops the MCP server
│   └── static/                #    Browser side
│       ├── login.html         #      Sign-in / create-account page
│       ├── index.html         #      Chat page layout
│       ├── style.css          #      All page styles
│       └── js/                #      Page code: core, markdown, chat, sidebar,
│                              #      windows, analytics, settings, main
│
├── tests/                     # 3. TESTS (pytest; run automatically by .github/workflows/tests.yml)
├── ml/                        # Training data and training script for the intent model
├── evals/                     # Evaluations: router tiers, trained model, harness (simulated backend)
├── scripts/                   # check_models.py (test your API keys) and .docx report generators
├── docs/                      # Design docs, explainers and reports
│   └── reports/               #   router_eval.md, ml_eval.md and generated .docx reports
└── workspace/                 # Sandboxed folder for cloned repositories (git-ignored)
```

---

## 📄 License

This project is licensed under the MIT License.
