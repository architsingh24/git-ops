# 🚀 Understanding `github-ops-mcp` (In Super Simple Words!)

> For the whole project (dashboard, routing, trained model, recursive harness), see [GUIDE.md](GUIDE.md). This page covers the MCP server only.

Welcome! If you are new to MCP or wondering what this project actually does, this guide explains everything in plain, simple English with zero confusing jargon.

---

## 💡 1. The 30-Second Summary

Imagine you are chatting with an AI assistant like Claude or ChatGPT. 

Normally, the AI **cannot** look at your local computer, cannot search GitHub directly, and cannot download (clone) projects for you. 

**`github-ops-mcp` is a bridge (or adapter) that gives the AI hands!** 

With this project running, you can ask the AI:
- *"Find me popular Python repositories about AI."*
- *"Give me a full summary of Facebook's React repository."*
- *"Clone this project onto my computer and show me the latest 5 commits."*
- *"What open issues or bugs does this repository have?"*

...and the AI can do all of that for you automatically and safely!

---

## 🔌 2. What is "MCP" in Simple Terms?

**MCP** stands for **Model Context Protocol**. 

Think of MCP like a **USB port for AI**:
- Before USB existed, every computer device had its own weird cable.
- USB made one standard plug that connects mice, keyboards, and flash drives to any computer.
- **MCP is the same standard plug, but for AI**: It allows any AI app (like Claude Desktop or Antigravity) to easily plug into tools, databases, and services.

This project is simply an **MCP Server** that provides **GitHub tools**.

---

## 🛡️ 3. Why is this Project Built So Carefully? (The 3 Superpowers)

If you give an AI direct access to your computer's terminal, it could accidentally run a dangerous command (like deleting files or overwriting your Git code). 

This project was built with **strict safety rules**:

### 1. No Password / Token Hassle 🔑
You don't need to generate, copy, or paste complicated GitHub API tokens into config files. If you are already logged in to GitHub using the official GitHub CLI (`gh auth login`) on your Mac/PC, this tool **automatically uses your existing login**.

### 2. A Safe "Sandbox" (Playpen) 🏖️
Whenever the AI clones a project, it downloads it into a dedicated folder called `workspace/`. 
The AI is **locked inside this playpen**—it cannot peek at or touch any other folders or personal files on your computer.

### 3. Safety Gloves (No Destructive Commands) 🥊
The server has a strict whitelist of allowed commands. 
- ✅ **Allowed**: Read-only actions like `git clone`, `git log`, `git status`, `git diff`, and searching GitHub.
- ❌ **Blocked**: Dangerous actions like `git push --force`, `git reset --hard`, deleting branches, or deleting repositories. The AI physically **cannot** run them!

---

## 🏗️ 4. How It Works Behind the Scenes

Here is the simple step-by-step journey of what happens:

```
    You (in Chat)
         │
         ▼
"Hey AI, give me a summary of facebook/react"
         │
         ▼
   AI Assistant (e.g. Claude)
         │
         ▼ (sends request over MCP)
   github-ops-mcp Server
         │
    ┌────┴────────────────────────┐
    │ 1. Checks safety rules       │
    │ 2. Asks GitHub CLI (gh)      │
    │ 3. Asks local Git            │
    └────┬────────────────────────┘
         │
         ▼ (returns clean data)
   AI Assistant reads the results
         │
         ▼
"Here is everything about React: 220k stars, top contributors, latest release v19..."
```

---

## 🧰 5. The 25 Tools (What can the AI do?)

The server gives the AI **25 specific abilities**, grouped into simple categories:

### 🔍 1. Finding & Reading Repos (Discovery)
- **`search_repos`**: Search GitHub by keywords (e.g., "fastapi starter").
- **`get_repo_info`**: Look up basic details of a repo (description, stars, owner).
- **`summarize_readme`**: Fetches the README file so the AI can read what a project does.

### 📊 2. Repo Stats & Insights (Numbers & Facts)
- **`get_repo_stats`**: Number of stars, forks, open issues, and watchers.
- **`get_contributors`**: Who built this project? (Top contributors and commit counts).
- **`get_language_breakdown`**: What languages are used? (e.g., 85% TypeScript, 15% CSS).
- **`get_topics`**: Tags attached to the repo (e.g., `machine-learning`, `web`).
- **`get_license`**: What open-source license does it have? (MIT, Apache, GPL, etc.).
- **`get_releases`**: Shows the latest official releases and versions.

### 🌟 3. The "Super Tool" (All-in-One Summary)
- **`generate_repo_summary`**: **The star of the show!** In just one command, it gathers the stats, languages, contributors, license, latest release, and README to give you a full 360° briefing of any repository in seconds.

### 📁 4. Downloading & Managing Code (Setup)
- **`clone_repo`**: Downloads the repository into the safe `workspace/` folder.
- **`pull_latest`**: Updates a previously downloaded repo with the newest code.

### 🌿 5. Branches & History
- **`list_branches`**: See all branches (e.g., `main`, `dev`, `feature-login`).
- **`checkout_branch`**: Switch to a different branch to look at its code.
- **`list_commits`**: View recent commit messages and who made them.
- **`get_file_history`**: See who changed a specific file over time.

### 🔎 6. Diffs & Changes
- **`get_status`**: See which files were edited or are untracked.
- **`get_diff`**: See exact line-by-line additions and deletions.
- **`compare_branches`**: See the differences between two branches.

### 🐛 7. Issues & Pull Requests
- **`list_open_issues`**: See open bugs and feature requests (can filter by labels like `bug`).
- **`list_pull_requests`**: See pull requests waiting for review.
- **`get_pr_diff`**: View the exact code changes proposed inside a Pull Request.

### 📈 8. Advanced Stats (Bonus Tools)
- **`get_default_branch_protection`**: Checks if rules protect the `main` branch.
- **`get_commit_activity`**: Shows how active developers have been week by week.
- **`get_network_info`**: Shows fork and repository network stats.

---

## 📂 6. Tour of the Codebase (What is each file?)

If you open the project folder, here is what each piece does:

```
git_ops/
├── pyproject.toml        # Tells Python what packages this project needs (MCP SDK, etc.)
├── README.md             # Standard project documentation and quickstart instructions
├── plan.md               # The original blueprint and interview demo guide
├── workspace/            # The safe playpen where all cloned repos live
│
└── src/github_ops_mcp/   # All the Python code lives here:
    ├── server.py         # The brain! Starts the server and registers the 25 tools
    ├── config.py         # Sets settings (like the workspace path and timeouts)
    ├── validators.py     # Checks that repo names are formatted properly ("owner/repo")
    ├── sandbox.py        # The security guard! Stops any file path from escaping workspace/
    ├── git_wrapper.py    # The safe way to talk to local Git
    ├── gh_wrapper.py     # The safe way to talk to the GitHub CLI (gh)
    │
    └── tools/            # Individual tool functions grouped by topic:
        ├── __init__.py       # Helper that wraps every tool in a nice error-handling box
        ├── discovery.py      # Search & README tools
        ├── setup.py          # Clone & pull tools
        ├── branches.py       # Branch and commit tools
        ├── comparison.py     # Diff & status tools
        ├── issues_prs.py     # Issues & PR tools
        ├── repo_stats.py     # Stats, languages, contributors, releases
        ├── repo_stats_ext.py # Advanced commit activity & branch protection
        └── repo_summary.py   # The all-in-one summary super tool
```

---

## 🏃 7. How Does It Run?

You can run the server in two different ways:

1. **For desktop AI apps (like Claude Desktop or Antigravity):**
   ```bash
   .venv/bin/python -m github_ops_mcp.server --stdio
   ```
   *In this mode, the app starts the server quietly in the background and talks to it through input/output pipes.*

2. **For remote or network apps (Web / HTTP):**
   ```bash
   .venv/bin/python -m github_ops_mcp.server --http --port 8000
   ```
   *In this mode, it runs like a web server at `http://127.0.0.1:8000/mcp`. Like a door with a key, it only lets in
   clients that send the access token (set `GITHUB_OPS_MCP_TOKEN`, or copy the printed one), and it only listens on
   this computer.*

---

## 🎯 Summary Takeaway

Think of **`github-ops-mcp`** as a **safe, smart GitHub assistant for your AI**. 

It handles all the heavy lifting—searching repos, downloading code, gathering stats, checking branches, and reading PRs—while keeping your computer completely secure!
