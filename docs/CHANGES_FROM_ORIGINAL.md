# Changes from the original GitHub repository

This document compares the project on the `dashboard-hardening` branch with
the original repository on GitHub,
[`NityaShukla25/github-ops-mcp`](https://github.com/NityaShukla25/github-ops-mcp).

| | |
| --- | --- |
| **Original (GitHub)** | `main` at `0340d60` "Initial commit: GitHub Operations MCP Server", plus `2fba7d0` "added dataset file" |
| **This version** | branch `dashboard-hardening`, built on `0340d60`, with GitHub's `main` merged in (not pushed) |
| **See every line** | `git diff origin/main dashboard-hardening` |

## Summary

The GitHub repository holds the **MCP server only**: 25 git/GitHub tools in
`src/github_ops_mcp/`, a README and a design plan. This version keeps that
server (with security fixes) and adds:

- a **web chat dashboard** with a login page, where a chatbot answers questions
  about repositories using the 25 tools;
- **adaptive model routing**: each message goes to the cheapest suitable AI
  model (or a free built-in agent), with automatic fallback;
- a **trained intent model** (tool and tier classifier) with its own dataset,
  and a **recursive harness** that splits requests into steps, routes each step
  separately and repairs failed tool calls;
- **185 automated tests**, a **router evaluation**, and a **CI workflow**;
- reorganised folders and updated documentation.

| Area | Original (GitHub) | This version |
| --- | --- | --- |
| MCP server (`src/`) | 25 tools; stdio and open HTTP mode | Same 25 tools; HTTP mode needs a token and is local-only; safer diff and branch handling |
| Web dashboard | Not in the repository | Chat app with login, encrypted key and chat storage, model routing, live progress |
| AI models | None (the server is used by an outside AI client) | Smart Agent (free) + Claude, OpenAI, Gemini, Groq, Ollama, chosen per message |
| Machine learning | None | Trained intent classifier (`ml/`, `dashboard/chatbot/intent.py`): 4,084 training examples (generated command-style and everyday sentences, plus the public CLINC150 dataset), tested on the GitHub dataset spreadsheet, 122 everyday messages and CLINC150's test split |
| Multi-step requests | None | Recursive harness (`dashboard/chatbot/harness.py`): decomposition, per-step routing, self-healing |
| Tests | None | 294 tests (`tests/`), router and model/harness evaluations (`evals/`), GitHub Actions workflow |
| Docs | `README.md`, `plan.md` | Updated README, `dashboard/README.md`, `docs/` folder with design docs and reports |
| Dependencies | `mcp` | `mcp`; optional extras `dashboard` (FastAPI, uvicorn, httpx, cryptography, anthropic), `dev` (pytest) and `ml` (scikit-learn, numpy, fastembed: retraining, and the MiniLM half of the intent model at runtime) |

---

## A note on the dashboard's history

When this work started, the project folder already contained a first version
of the web dashboard (`dashboard/`, about 8,400 lines including a floating
"agent" feature), `run_dashboard.sh`, report scripts and several design
documents. **None of these had been pushed to GitHub.** They were committed
for the first time on this branch in `b903ced`, together with the first round
of fixes (so the unfixed first version is not in git history), and changed
further in later commits. Compared with GitHub, the whole dashboard is new;
section 2 also says what changed from that first local version.

---

## 1. MCP server (`src/github_ops_mcp/`)

This is the only code that exists on GitHub. The 25 tools and their behaviour
are unchanged except where noted.

**`server.py` — HTTP mode is locked down**
- *Before:* `--http` started an open server: anyone who could reach the port
  could run the tools with the host's `gh` login, and `--host 0.0.0.0` exposed
  it to the network.
- *Now:* HTTP mode requires `Authorization: Bearer <token>` (from
  `GITHUB_OPS_MCP_TOKEN`, or a random token printed at start), refuses requests
  whose `Host`/`Origin` is not this machine (DNS-rebinding protection), and
  refuses to listen on anything but `127.0.0.1`/`localhost`.
- The tool list is now one `TOOLS` list and a `build_server()` function, so the
  same tools are registered for stdio and HTTP mode.
- stdio mode (Claude Desktop / Claude Code) is unchanged.

**`validators.py` — safer branch names**
- Branch names may no longer start with `-` (git would read them as options)
  or contain `..` (range syntax).

**`tools/comparison.py` — `get_diff`**
- `base` and `head` are now optional: with neither given it shows uncommitted
  changes against `HEAD`. Giving only one is an error.
- A `--` separator is passed to git so refs can't be read as options.

**`tools/branches.py` — `list_commits`**
- `n` is limited to 1–100.

---

## 2. Web dashboard (`dashboard/`) — new compared with GitHub

### What it does
You open `http://127.0.0.1:8501`, create a local account, and chat. Each reply
can use the MCP tools (search GitHub, clone, list branches, read diffs, …).
Under each answer, a "Details" link shows which model answered, which tools
ran, the tokens used and the cost.

### Security
| Problem in the first local version | Now |
| --- | --- |
| The API accepted requests from **any website** (`allow_origins=["*"]`), so a page you visited could run tools with your GitHub login and read private-repo data | Only the dashboard's own page may call the API; foreign `Origin` and `Host` headers get `403` |
| No login | Local account (username + password, scrypt-hashed); every API call needs a session cookie (HttpOnly, SameSite=Strict); 5 wrong passwords pause sign-in for 30 s |
| API keys stored in plain text in the browser's `localStorage` | Keys stored on the server, **encrypted with a key derived from your password**; the page only sees the last 4 characters |
| The MCP server was started automatically and had no authentication | Not started automatically (the chat doesn't need it); token-protected when started from Settings |
| Markdown links could use any URL scheme (e.g. `javascript:`) | Only `http(s)` links are clickable |

### Chatbot and routing (`dashboard/chatbot/`)
Implements section 1 of `docs/AI_ROUTING_RECURSIVE_HARNESS_AND_TOKENOMICS.md`.

- **Tiers:** each message is classified as
  - **Tier 0** – direct commands (clone, list branches, git status) → free **Smart Agent**;
  - **Tier 1** – lookups and summaries → fast model (Groq GPT-OSS 120B, Gemini 3.5 Flash-Lite, GPT-6 Luna, Claude Haiku 5.5);
  - **Tier 2** – debugging, reviews, comparisons → strong model (Claude Opus 5.5, GPT-4o, Gemini 3.8 Flash).
- The first model in the tier with a saved key answers; if it fails, the next
  is tried, ending with the Smart Agent. "Auto" is the default; any model can
  be picked manually.
- **Tool use:** models get the tool list and may call tools for up to 3
  rounds (e.g. clone, then list branches) before answering. The Smart Agent
  splits "do X and then Y" into steps.
- **Live progress:** replies stream status lines ("Asking Claude Haiku…",
  "Running list_branches…") while you wait (`/api/chat/stream`).
- **Token accounting:** exact token counts from each provider, priced per
  model; the Smart Agent is estimated and free.
- The Anthropic models use the official `anthropic` SDK; the others use their
  HTTP APIs.

Bugs fixed compared with the first local version:
- the built-in agent called several tools with wrong argument names
  (`limit` instead of `n`, `base/head` instead of `branch_a/branch_b`, …), so
  those features always failed;
- most reply templates expected the wrong data shape (commits always showed
  "No commits found", branches "None"; issues and PR lists crashed);
- "pull requests on X" ran `git pull` instead of listing PRs;
- the AI-model paths ran the keyword agent's tool instead of letting the model
  choose, and only OpenAI used tool calling at all;
- model names and prices were out of date (checked against the providers'
  pages on 2026-12-03).

### Trained intent model (`ml/`, `dashboard/chatbot/intent.py`)
- **Dataset:** 4,084 training sentences labelled with a tool (25 tools,
  `none` for unsupported requests, `chat` for conversation and non-GitHub
  requests) and a tier: 1,542 from 257 command-style templates
  (`ml/templates.py`), 1,234 from 219 everyday-language templates
  (`ml/human_templates.py`: questions, hints, slang) and 1,308 real sentences
  from the public CLINC150 dataset (`ml/data/clinc150/`, CC BY 3.0).
  The 79 cases of `github_ops_mcp_test_dataset.xlsx` (the file from GitHub
  commit `2fba7d0`) and the 50 router cases are kept as test sets only.
- **Models:** TF-IDF + logistic regression (plain-Python JSON), MiniLM
  sentence embeddings + logistic regression, and the two combined (deployed when
  `fastembed` is installed; TF-IDF alone otherwise). Hyperparameters, the mixing
  weight and the "unsure" confidence bar are chosen by cross-validation that
  holds out whole templates.
- **Results:** everyday messages 90% (old model 80%), non-GitHub sentences left
  alone 99.6% (old 52%), spreadsheet tool 90% (keyword rules 61%), deployed
  tier 92% (rules 86%).
- **Unsure → ask:** without a paid model, a low-confidence message gets "did
  you mean: 1. … 2. …" and a reply of "1" runs that option.
  Full report: [`docs/reports/ml_eval.md`](reports/ml_eval.md).
- Used by the router (tier), the Smart Agent (tool, rules as fallback) and the
  harness (each step). Arguments are read from the text by rules
  (`dashboard/chatbot/slots.py`).

### Recursive harness (`dashboard/chatbot/harness.py`)
- **Decomposition:** splits a request into steps (sentences, one step per
  repository, "then" sequences, paired questions, lists), recursively up to
  depth 2 and 6 steps.
- **Per-step routing:** each step's tool and tier come from the trained model;
  confident steps run locally for free, others go to a paid model chosen for
  that step's tier. One model call at the end writes the answer when the
  request needs reasoning.
- **Self-healing:** clones a repository that isn't cloned yet, swaps an unknown
  branch for the closest real one, retries temporary errors; never retries
  safety errors. Bounded at 10 tool calls per request.
- **Results** (simulated GitHub/git, `evals/sim_backend.py`): end-to-end success
  on the 79 spreadsheet cases from a fresh workspace 80%, against 63% for the
  trained model without the harness and 30% for the original keyword agent.
- Used automatically for Tier 0 actions and multi-step requests; the chat's
  "Details" shows each step and repair.

### Talking with the user (`dashboard/chatbot/directives.py`)
- Instructions in the message are followed: "use the smart agent to …",
  "ask Claude: …", "do it for free", "from now on use Gemini" (also switches
  the model picker), "go back to auto".
- When the requested model has no key or fails, the reply says so and names
  the model that answered.
- The free agent answers greetings, thanks and "help"; asks for a missing
  repository instead of guessing one; joins the user's short answer to the
  original request; and remembers the repository mentioned earlier.

### Model limits (`dashboard/limits.py`)
- The Analytics window shows, per model, its real rate limits as bars ("41 of
  50 left · full again in 12s"), "≈ N more messages now", usage and cost today
  and this month, and a "Paused" notice after a rate-limit error.
- Anthropic, OpenAI and Groq limits are read from the headers of every reply.
  Gemini sends none, so calls are counted locally against limits learned from
  its quota errors or typed in from Google AI Studio; daily quotas reset at
  midnight Pacific.
- Calls are logged (time, model, tokens) so counts survive restarts.

### Chat history
- Stored on the server per account, encrypted like the API keys, so it
  follows you to any browser (`dashboard/conversations.py`). Chats saved by
  the old version in the browser are moved over automatically.

### Removed
- The **agent feature**: the "agent nest", draggable floating agent capsules,
  agent-to-agent dialogues, the Agents Drop Box in the sidebar, and the agent
  profiles in the backend (about 700 lines of JavaScript and 100+ CSS rules).

### Interface
- Answer first: the model, tier, tools, tokens and cost moved behind a
  "Details" link under each reply.
- Composer reduced to the text box, model picker and send button.
- Smart Agent replies shortened (no tips or emoji headings; README snippets as
  plain text).
- Fixed Markdown rendering of `---`, `####` and multiple lists.

### Code structure
| First local version | Now |
| --- | --- |
| `backend.py` | `server.py` |
| `ai_engine.py` (engine, keyword agent, 5 provider functions) | `chatbot/engine.py`, `chatbot/router.py`, `chatbot/providers.py`, `chatbot/models.py`, `chatbot/smart_agent.py` |
| `mcp_manager.py` | `mcp_tools/registry.py` (tool list), `mcp_tools/runner.py` (run tools, MCP process) |
| `token_tracker.py` | `usage.py` |
| — | `auth.py`, `conversations.py`, `chatbot/intent.py`, `chatbot/slots.py`, `chatbot/harness.py` |
| `static/app.js` (1,856 lines) | `static/js/` — 8 files (core, markdown, chat, sidebar, windows, analytics, settings, main) |
| `static/index.html` (2,767 lines, with a full copy of the CSS inline) | `static/index.html` (448 lines) + `static/style.css` as the only stylesheet |
| — | `static/login.html` |

A walk-through of one message, file by file, is in
[`dashboard/README.md`](../dashboard/README.md).

---

## 3. Tests, evaluation and CI — new

- **`tests/`** — 294 tests, no API keys or network needed (AI and GitHub
  calls are faked): sandbox and command allowlists, the git tools against a
  real temporary repo, the gh tools, MCP HTTP authentication, login and
  encryption, chat history, routing and fallback, multi-step tool use,
  streaming, and the dashboard's security checks.
- **`evals/`** — 50 hand-labelled prompts and a scorer for the router.
  Result: right tier for **43/50 (86%)**, about **73% cheaper** than always
  using the strongest model. Full report:
  [`docs/reports/router_eval.md`](reports/router_eval.md). A test fails if the
  score drops. (These were the keyword rules' numbers; the trained tier model
  now scores 46/50, 92%.)
- **`evals/run_ml_eval.py`** — tool choice, arguments, tier choice and
  end-to-end success for keyword rules vs the trained model vs the trained
  model with the recursive harness, on a simulated GitHub/git backend
  (`evals/sim_backend.py`); also estimated paid-model cost. Report:
  [`docs/reports/ml_eval.md`](reports/ml_eval.md).
- **`.github/workflows/tests.yml`** — runs the tests on Python 3.11 and 3.12 and
  adds the router report to each run (starts working once the branch is
  pushed).
- **`scripts/check_models.py`** — checks each saved API key with two small real
  requests, after showing the estimated cost and asking first.

---

## 4. Project layout and documentation

| Original (GitHub) | Now |
| --- | --- |
| `plan.md` at the top level | `docs/plan.md` (HTTP section updated: local-only with a token; SSH tunnel for remote demos) |
| — | `docs/` also holds the design documents that were only local before: `PROJECT_EXPLAINED.md`, `AI_ROUTING_RECURSIVE_HARNESS_AND_TOKENOMICS.md` (with an implementation-status note), `NLP_ARCHITECTURE_AND_PAPERS.md`, `DOCS_PACK_FOR_CLAUDE.md`, this file |
| — | `docs/reports/`: router evaluation and the `.docx` reports; `scripts/` now saves reports there |
| `README.md` (MCP server only) | Rewritten: dashboard, routing, security, accurate tool signatures, tests; overstated claims removed |
| `pyproject.toml`: `mcp` only | Adds optional extras `dashboard` and `dev`, and pytest settings |
| `.gitignore` | Also ignores `.DS_Store` and `.pytest_cache/` |

---

## 5. Sync with GitHub

- GitHub's `main` (including `2fba7d0`, which adds
  `github_ops_mcp_test_dataset.xlsx`) was merged into this branch in
  `c7ddc33`, so the branch contains everything on GitHub.
- **Nothing has been pushed** to GitHub.

## 6. Known limits

- The AI-model paths were tested with simulated responses; real calls need
  your keys (`scripts/check_models.py`).
- Parts of the routing design doc not built: independent sub-agents,
  pre-call token counting, and word-by-word streaming of answers (progress is
  streamed; the answer arrives whole).
- The router misroutes 4 of the 50 evaluation prompts; they are listed in the
  report.
- The intent model's training sentences were written by the same author as
  the test sets, so real-world accuracy is likely lower; the harness's
  splitting rules were debugged on spreadsheet failures (see `ml_eval.md`).
- The README shows an MIT license, but there is no `LICENSE` file.

## 7. Commits on this branch

| Commit | Change |
| --- | --- |
| `b903ced` | Add the (previously local-only) dashboard; lock down its API; fix tool calls; add tests |
| `f23e5cc` | Login, adaptive router, dashboard restructure, quieter chat UI |
| `46b19d1` | Token-protected HTTP MCP server, no auto-start, stricter branch names |
| `94f2415` | Split `app.js` into one file per part of the page |
| `1f8e7b6` | Multi-step requests and live progress |
| `8b935d7` | Chat history on the server, encrypted per account |
| `7e5001d` | Router evaluation, updated model list, model check script, CI |
| `d1c2127` | Documentation brought in line with the code |
| `cd69e90` | This document |
| `c7ddc33` | Merge GitHub's `main` (dataset file) |
