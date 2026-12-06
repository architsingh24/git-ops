# The complete guide to GitHub Ops MCP, in simple words

This guide explains the whole project: what it is, how each part works, how to
run it, and why it was built this way. No prior knowledge is assumed. Words
that might be new are explained when they first appear, and there is a
glossary at the end.

**Contents**

1. [The project in one minute](#1-the-project-in-one-minute)
2. [Background ideas you need](#2-background-ideas-you-need)
3. [Part 1: the MCP server and its 25 tools](#3-part-1-the-mcp-server-and-its-25-tools)
4. [How the project keeps things safe](#4-how-the-project-keeps-things-safe)
5. [Part 2: the web dashboard](#5-part-2-the-web-dashboard)
6. [How one chat message gets answered](#6-how-one-chat-message-gets-answered)
7. [Choosing a model: tiers and routing](#7-choosing-a-model-tiers-and-routing)
8. [The trained model (the machine learning part)](#8-the-trained-model-the-machine-learning-part)
9. [The recursive harness](#9-the-recursive-harness)
10. [Tokens and cost](#10-tokens-and-cost)
11. [Testing and measuring](#11-testing-and-measuring)
12. [Where everything lives (file map)](#12-where-everything-lives-file-map)
13. [How to run it](#13-how-to-run-it)
14. [Numbers worth remembering](#14-numbers-worth-remembering)
15. [Honest limits](#15-honest-limits)
16. [Questions an evaluator might ask](#16-questions-an-evaluator-might-ask)
17. [Glossary](#17-glossary)

---

## 1. The project in one minute

**The problem.** AI assistants such as Claude or ChatGPT are good at talking,
but on their own they can't look at GitHub or at the code on your computer.
If you ask "what changed in the last 5 commits of my project?", they can only
guess.

**The solution.** This project gives an AI a set of **25 safe tools** for
GitHub and git: search for repositories, read their statistics, download
(clone) them, look at branches, commits, differences, issues and pull
requests. The AI picks a tool, the tool does the real work, and the AI
answers from the real result.

**The two parts.**

| Part | What it is | Who uses it |
| --- | --- | --- |
| **MCP server** (`src/github_ops_mcp/`) | The 25 tools, packaged in a standard way (MCP) | Any AI app that speaks MCP, such as Claude Desktop or Claude Code |
| **Web dashboard** (`dashboard/`) | A chat website that runs on your computer, with its own chatbot that uses the same 25 tools | You, in a browser |

**What makes the chatbot special.**

- It picks the **cheapest AI model that can do the job** for each message
  (adaptive routing), and falls back to another if one fails.
- A **trained machine-learning model** reads each message and predicts which
  tool it needs and how hard it is.
- A **recursive harness** breaks complicated requests into small steps, runs
  each step the cheapest way, and fixes failed steps by itself.
- It works even with **no API keys at all**, using a free built-in agent.

---

## 2. Background ideas you need

**Git.** A program that keeps the history of a code project. Every saved
change is a **commit**. A **branch** is a separate line of work (for example
`main` for the finished version and `feature/login` for work in progress).
A **diff** shows exactly which lines changed between two versions.

**GitHub.** A website that stores git projects online. Each project is a
**repository** ("repo"), named `owner/repo`, for example `facebook/react`.
People report problems as **issues** and propose changes as **pull requests**
(PRs).

**Cloning.** Downloading a full copy of a repository to your computer. In
this project, clones go into a folder called `workspace/`, and each one is
named `owner__repo` (two underscores), for example `facebook__react`.

**`gh`.** GitHub's official command-line program. The tools use it to talk to
GitHub, with the login you already set up for it. That's why this project
never asks for or stores your GitHub password or token.

**LLM.** "Large language model": the AI behind chatbots (Claude, GPT, Gemini,
Llama). You reach most of them over the internet with an **API key**, a
secret code you get from the company, which also bills you.

**MCP (Model Context Protocol).** A standard "plug" between AI apps and
tools. Think of it as USB for AI: if a tool speaks MCP, any MCP-aware AI app
can use it without custom code. The tools here are written once and work in
Claude Desktop, Claude Code and other MCP apps.

**Tool calling.** Modern LLMs can answer in two ways: with text, or with a
request like "please run `list_commits` with `repo_path=facebook__react`,
`n=5`". The program runs the tool, gives the model the result, and the model
writes the final answer. The model never runs anything itself.

---

## 3. Part 1: the MCP server and its 25 tools

The server lives in `src/github_ops_mcp/`. `server.py` registers the 25
tools; each tool is a small Python function in `src/github_ops_mcp/tools/`.

Every tool returns the same shape of answer, so callers always know what to
expect:

```json
{"ok": true,  "data": { ... }, "error": null}
{"ok": false, "data": null,    "error": "what went wrong"}
```

**The tools, by group:**

| Group | Tools | What they do |
| --- | --- | --- |
| Discovery | `search_repos`, `get_repo_info`, `summarize_readme` | Find repos by keyword; basic facts; read the README |
| Statistics | `get_repo_stats`, `get_contributors`, `get_language_breakdown`, `get_topics`, `get_license`, `get_releases` | Stars, forks, top contributors, languages in %, tags, license, releases |
| Extra statistics | `get_default_branch_protection`, `get_commit_activity`, `get_network_info` | Branch protection rules, commits per week for a year, forks |
| All-in-one | `generate_repo_summary` | Runs several of the above and combines them into one report |
| Workspace | `clone_repo`, `pull_latest` | Download a repo into `workspace/`; fetch its newest commits |
| Branches and history | `list_branches`, `checkout_branch`, `list_commits`, `get_file_history` | List or switch branches; recent commits; commits that touched one file |
| Differences | `get_status`, `get_diff`, `compare_branches` | Uncommitted changes; line-by-line diff; how far ahead/behind two branches are |
| Issues and PRs | `list_open_issues`, `list_pull_requests`, `get_pr_diff` | Open issues (optionally by label); open PRs with their test status; a PR's changes |

**Two ways to run the server:**

- **stdio mode** (normal): an AI app such as Claude Desktop starts the server
  itself and talks to it through a private pipe. Nothing is opened to the
  network.
- **HTTP mode** (`--http`): the server listens at `http://127.0.0.1:8000/mcp`
  for apps that connect over HTTP. Because the tools act with your GitHub
  login, this mode is locked: it needs a secret **token** with every request,
  only listens on your own computer, and refuses requests that pretend to come
  from elsewhere.

---

## 4. How the project keeps things safe

The AI is never trusted to behave. Safety is enforced in code, in layers:

1. **Read-mostly by design.** There is no tool for pushing, deleting,
   resetting, rebasing or running shell commands. If no tool exists, the AI
   can't do it.
2. **Command allowlists.** Even inside the tools, git may only run `clone`,
   `pull`, `branch`, `checkout`, `status`, `diff`, `log`, `rev-list` and
   `shortlog` (`git_wrapper.py`). `gh` may only use `search`, `repo`, `issue`,
   `pr`, `release` and `api`, and never `repo delete/edit/create/fork/archive/rename`
   (`gh_wrapper.py`). Flags such as `--force` and `--hard` are blocked.
3. **A sandbox.** Every local path must stay inside `workspace/`. A request
   for `../../etc` or `../../../etc/passwd` is refused (`sandbox.py`).
4. **Name checks.** Repository names must look like `owner/repo`; branch names
   may only use safe characters and may not start with `-` or contain `..`
   (`validators.py`). So `octocat/Hello-World; rm -rf /` is rejected before
   anything runs.
5. **No shell.** Commands are run as a list of words, never through a shell,
   so tricks like `; rm -rf /` can't sneak in.
6. **Time limits.** Every command stops after 30 seconds.

The dashboard adds its own protection (section 5).

---

## 5. Part 2: the web dashboard

Start it, open `http://127.0.0.1:8501`, and you get a chat website that only
exists on your computer.

**What you see:**

- **Login page.** The first visit asks you to create a local account
  (username and password). Later visits ask you to sign in.
- **Chat.** Type a question; the answer appears first, and a small
  **Details** link under it shows how it was made: which model answered,
  which tier, the steps the harness took, which tools ran (with their inputs
  and results), tokens used and cost.
- **Live progress.** While you wait, a status line says what is happening:
  "Split into 2 steps…", "Running list_branches…", "Fixing: cloning…",
  "Asking Claude Haiku…".
- **Model picker.** "Auto" lets the router choose (recommended); you can also
  force one model, or just say so in the chat (section 7).
- **Sidebar.** Your past conversations.
- **Pop-up windows.** A catalog of the 25 tools (you can run any tool by hand),
  token and cost analytics per model, and Settings.
- **Settings.** Paste API keys (optional), choose an Ollama address, and start
  or stop the standalone MCP server and copy its token.

**How your data is protected:**

| Thing | How it is stored |
| --- | --- |
| Password | Never stored. Only a salted **scrypt hash** (a one-way fingerprint) is kept |
| API keys | Encrypted with a key made from your password; the page only ever sees the last 4 characters |
| Chat history | Stored on your computer, encrypted the same way, so it follows you to any browser on this machine |
| Where | `~/.github_ops_mcp/` (or the folder in `DASHBOARD_DATA_DIR`), readable only by your user |

- **Sessions.** After signing in, the browser gets a session cookie that
  scripts can't read and other websites can't use (HttpOnly, SameSite=Strict).
  It lasts 12 hours.
- **Wrong passwords.** After 5 wrong passwords, sign-in pauses for 30 seconds.
- **Other websites are blocked.** A website you visit in another tab can't
  secretly call the dashboard: requests from any other origin get "403
  Forbidden".
- **DNS-rebinding protection.** Requests with an unexpected `Host` are refused
  too. DNS rebinding is a trick where a hostile domain is made to point at
  your computer.

---

## 6. How one chat message gets answered

Example: you type **"clone octocat/Hello-World and show the last 3 commits"**.

1. **Browser** (`static/js/chat.js`) sends your text, the chosen model
   ("Auto") and the last few messages to the server, then listens for
   progress updates.
2. **Server** (`dashboard/server.py`) checks you are signed in and adds your
   saved API keys.
3. **Router** (`chatbot/router.py`) asks the **trained model** how hard the
   message is. Its answer is Tier 0, a direct action.
4. Because it is a Tier 0 action with two steps, it goes to the **recursive
   harness** (`chatbot/harness.py`):
   - it splits the message: step 1 "clone octocat/Hello-World", step 2
     "show the last 3 commits octocat/Hello-World";
   - for step 1 the trained model says `clone_repo`, and `slots.py` reads
     `owner_repo = octocat/Hello-World`, so the tool runs;
   - for step 2 the trained model says `list_commits`, and `slots.py` reads
     `repo_path = octocat__Hello-World` and `n = 3`, so the tool runs;
   - both steps run locally, so no paid AI is needed.
5. The tools (`mcp_tools/runner.py`) run the real functions from
   `src/github_ops_mcp/`, which call git and `gh`.
6. **Usage** (`usage.py`) records the tokens and cost: here an estimate, and
   $0.
7. **Browser** shows the answer; **Details** lists the two steps, both
   "free, local". The conversation is saved, encrypted.

For a harder question, such as **"review PR #12 on acme/demo and tell me if
it is safe to merge"**, step 3 says Tier 2, the message goes to a strong model
(for example Claude Opus), and that model calls the tools it needs (up to 3
rounds) before answering.

---

## 7. Choosing a model: tiers and routing

Not every question needs the most expensive AI. "List the branches" needs no
AI at all; "review this pull request for security problems" needs a strong
one. So each message gets a **tier**:

| Tier | Kind of message | Who answers | Example |
| --- | --- | --- | --- |
| **0** | A direct action or plain listing | The **Smart Agent**: free, runs on your computer, no API key | "clone pallets/flask", "git status for acme__demo" |
| **1** | A lookup that needs a short summary | A **fast, cheap model** | "search for vector databases in rust", "summarize facebook/react" |
| **2** | Real reasoning: debugging, reviews, comparisons, "why" | A **strong model** | "review PR #12 and tell me if it is safe to merge" |

**The models the project knows** (`chatbot/models.py`):

| Company | Tier 1 (fast) | Tier 2 (strong) | Key needed |
| --- | --- | --- | --- |
| Groq | GPT-OSS 120B | – | Groq key (free tier) |
| Google | Gemini 3.5 Flash-Lite | Gemini 3.8 Flash | Gemini key (free tier) |
| OpenAI | GPT-6 Luna | GPT-4o | OpenAI key (paid) |
| Anthropic | Claude Haiku 5.5 | Claude Opus 5.5 | Anthropic key (paid) |
| Ollama | Any model you run locally | – | None, just the local address |

**How the router picks** (`router.py`):

1. Decide the tier (with the trained model; very long messages count as
   Tier 2).
2. Tier 0 goes to the Smart Agent (through the harness).
3. Otherwise it takes the **first model in that tier you have a key for**. If
   there is no key for that tier, it uses the other tier. With no keys at
   all, the Smart Agent answers.
4. **Fallback chain:** if a model fails (no credit, rate limit, network
   problem), the next one is tried, and the last resort is always the Smart
   Agent, so you always get an answer.

This "try cheap first, have backups" idea comes from research on cost-saving
model cascades (FrugalGPT).

**You can tell it who should answer, in plain words** (`chatbot/directives.py`):

| You type | What happens |
| --- | --- |
| "use the smart agent to search for mcp servers" | This message goes to the free Smart Agent, even if you have keys |
| "summarize pallets/flask with gemini", "ask haiku: …" | This message goes to that model (or that company's model for the tier) |
| "do it for free", "without paid models" | The Smart Agent answers |
| "from now on use opus", "switch to gemini" | It confirms, and the model picker switches for later messages |
| "go back to auto" | Automatic routing again |

The instruction is removed before the request is handled. Searches such as
"find repos built with gemini" are not mistaken for instructions. If the
model you asked for has no key, or fails, the answer starts with a short
note saying so and naming the model that answered instead.

**The free agent also talks back:**

- It answers greetings, thanks, "help" and "who are you" with a friendly
  explanation of what it can do.
- If a detail is missing ("show the last 3 commits" when it can't tell which
  repository), it **asks** ("Which repository?…") instead of guessing. Your
  next short reply ("pallets/flask") is joined to the original request.
- It remembers the repository you mentioned earlier, so "now list its
  branches" works.

---

## 8. The trained model (the machine learning part)

### What it does

A small model reads a message and predicts two things:

- **the tool**: which of the 25 tools it needs, or `none` (something not
  allowed, like "push my changes") or `chat` (a general question like
  "what is a rebase?");
- **the tier**: 0, 1 or 2.

It replaced hand-written keyword rules ("if the message contains 'info',
use `get_repo_stats`"), which broke easily: "give me quick info on
octocat/Hello-World" picked the statistics tool instead of the info tool, and
"push my changes to origin" ran `get_status` instead of saying no.

### The dataset

You can't train a model without examples. They come from three places
(`ml/build_dataset.py`):

1. **Command-style templates** (`ml/templates.py`). 257 sentence patterns, each
   labelled with the right tool and tier. For example,
   `"show the last {n} commits of {path}"` is labelled `list_commits`, Tier 0.
   Each is filled up to 6 times with real-looking values (repository names,
   folders, branches, numbers, search topics, file names, labels) and varied:
   polite openings ("can you…"), endings ("…thanks"), capitals, the odd typo.
   **1,542 examples.**
2. **Everyday-language templates** (`ml/human_templates.py`). People rarely type
   commands. They ask ("is X still alive?"), hint ("I wanna look at the code of
   X"), describe a goal ("thinking of using X, what should I know?") and use
   slang ("u", "rn", "pls"). 219 patterns like these, varied the way people chat
   (no capitals, no punctuation, "yo", "quick q:"). **1,234 examples.**
3. **A public dataset of real human sentences: CLINC150** (Larson et al.,
   EMNLP 2019, free to use with credit; `ml/data/clinc150/`). Thousands of
   sentences written by real people for 150 everyday intents: small talk
   ("who made you", "thanks") and things like weather, banking and travel. All
   are labelled `chat`: they teach the model what *isn't* a GitHub request.
   **1,308 examples** (a fixed sample per intent).

**Result:** 4,084 labelled training examples (`ml/data/train.jsonl`).

**Test data (never used for training):**

- the **79 test cases** in `github_ops_mcp_test_dataset.xlsx`, used to test
  tool choice;
- the **50 hand-labelled prompts** in `evals/router_cases.jsonl`, used to test
  tier choice;
- **122 everyday-language messages** in `evals/human_cases.jsonl` ("who
  actually writes the code in golang/go", "lol ok", "book me a cab"), written
  *before* the everyday training sentences;
- **CLINC150's own test split**: 5,500 non-GitHub sentences.

To keep the test fair, none of the repository names, branches or sentences
from the test sets appear in the training data.

### How the model works

**Step 1: normalise.** Names and numbers are replaced with placeholders.
"Show 3 commits in octocat__Hello-World" becomes
"show NUM commits in PATH". The model learns the *wording* of a request,
not repository names.

**Step 2: turn text into numbers** (TF-IDF). The model counts:

- single words ("commits");
- pairs of words ("pull request" is different from "pull latest");
- 3-letter pieces of words ("bra", "ran", "anc"…), which make it cope with
  typos and word forms ("branch" and "branchs" share most pieces).

**TF-IDF** gives each of these a weight. A word that appears in nearly every
message, such as "the", counts little; a telling word, such as "contributors",
counts a lot.

**Step 3: classify** (logistic regression). For each possible tool, the model
has learned a weight for every feature. It adds up the weights of the features
in the message and turns the totals into probabilities, for example
"`list_commits` 93%, `get_file_history` 4%, …". It picks the highest one and
also reports how sure it is.

**If it isn't sure** (below a confidence bar that is learned in training, see
below), it doesn't act on the guess. With an API key, the message goes to a
paid model. Without one, the free agent asks:

> **I'm not sure I understood.** Did you mean:
> **1.** give a full overview of octocat/Hello-World
> **2.** show basic info about octocat/Hello-World

Replying "1" or "the second one" runs that option.

### Three models were compared

| | A. TF-IDF + logistic regression | B. MiniLM + logistic regression | C. A and B combined |
| --- | --- | --- | --- |
| How it reads text | Counts words and word pieces | A small pre-trained neural network turns the sentence into 384 numbers that capture its *meaning* | Averages A's and B's answers |
| Everyday messages (122) | 84% | 89% | **90%** |
| Non-GitHub messages correctly left alone (5,500) | 94.9% | 99.2% | **99.6%** |
| Right tool (79 spreadsheet cases) | **94%** | 84% | 90% |
| Right tier (50 router cases) | **90%** | 88% | 88% |
| Speed | 0.02 ms per message | about 1 ms | about 2 ms |
| Needs to run | Plain Python and a 2.4 MB file | Extra library and an 86 MB download | same as B |

The old keyword rules got the tool right **61%** of the time and the tier
**86%**. The old model (trained on commands only) understood 80% of the
everyday messages and wrongly ran a GitHub tool for about **half** of the
non-GitHub ones ("tell me a joke" ran the repository summary).

**Model C is used in the app** when the `fastembed` library is installed
(`pip install -e ".[ml]"`), because it understands everyday language best. A
neural embedding knows that "is X still alive?" means the same as "commit
activity of X" even though they share no words. It gives up three of the
command-style spreadsheet cases, which word counting reads best. The 86 MB
MiniLM model loads in the background when the dashboard starts; until it is
ready, or without `fastembed`, **model A** answers alone. A's weights are plain
JSON (`dashboard/chatbot/trained/intent_model.json`) read by standard Python,
so the dashboard never needs scikit-learn. Set `GITOPS_EMBEDDINGS=0` to use A
only.

### How the settings were chosen fairly

Logistic regression has a setting (`C`) for how strongly it trusts the training
data, and an option to give rare classes more weight. There are fewer Tier 2
examples than others, so that option matters. Both were chosen by
**cross-validation**:

- the training data is split into 5 parts, the model is trained on 4 and
  tested on the 5th, and this is repeated so every part is tested once;
- whole templates are held out together, so the model is always tested on
  sentence patterns it has never seen.

The same out-of-fold predictions also choose:

- **how much C trusts A vs B**: 70% A for the tool, 100% B for the tier;
- **the confidence bar**: the level that 90% of *correct* predictions reach.
  Below it a prediction counts as unsure (the bar is saved with the model).

The test sets were not used for these choices. Training is repeatable:
running it again gives exactly the same model file.

### Reading arguments

The model picks the tool; `dashboard/chatbot/slots.py` finds the values the
tool needs: repo, folder, branches, number, file, label, PR number and search
words. For example, "show open bug issues in cli/cli" gives
`owner_repo = cli/cli` and `label = bug`. These are rules, not learned.

---

## 9. The recursive harness

### The problem it solves

Normally one AI model gets the whole request and does everything. That causes
three problems:

- **Cost.** Even the easy parts of a request use an expensive model.
- **Complex requests** ("compare A and B", "check X, Y and Z") need several
  tools in the right order.
- **Fragility.** One failed tool call ("that repo isn't cloned yet") ruins the
  answer.

A **harness** is the program wrapped around the AI that controls how the work
is done. This one is **recursive** because it breaks a task into smaller
tasks, and breaks those down again if needed.

### What it does (`dashboard/chatbot/harness.py`)

**1. Break the request into steps (recursively).** It looks for:

| Pattern | Example | Steps |
| --- | --- | --- |
| Several sentences | "Is it worth contributing to a/b? Check activity and issues." | the question, then "Check activity and issues" |
| Several repositories | "Compare facebook/react and vuejs/core: which has more stars?" | one step per repository |
| An explicit sequence | "clone a/b and then list its branches" | clone, then list branches (it remembers "its" means a/b) |
| Two questions in one | "Which branch am I on, and is anything uncommitted?" | two steps |
| A list of things | "Check activity and issues" | "check activity", "check issues" |

Each piece is checked again. "Check activity and issues" above was split a
second time, which is the recursive part. Limits stop it from running away:
at most 2 levels deep, 6 steps and 10 tool calls per request. It never
splits inside quoted text, so `'bad branch;rm -rf'` stays one value.

**2. Route each step on its own.** For every step, the trained model predicts
the tool and the tier:

- **Confident, with all arguments found:** the tool runs **locally, for
  free**.
- **Not sure:** that step alone goes to a paid model chosen for **that
  step's** tier, so an easy step never pays for an expensive model.
- **Not allowed** (push, delete…): it explains politely and runs nothing.

**3. Fix failures by itself (self-healing).** When a tool fails, the error
is recognised and repaired, at most twice per step:

| Error | Fix |
| --- | --- |
| "not found: …/workspace/owner__repo" (not cloned yet) | Clone the repository, then try again |
| "unknown revision" / "did not match any" (wrong branch name) | List the real branches, use the closest one (e.g. `main` → `master`), try again |
| Timeout or rate limit | Try once more |
| Safety errors (path outside the workspace, bad names) | **Never "fixed"**: these are reported as they are |

**4. Write the answer.** If the request needs thinking ("which is better?"),
**one** model call writes the answer from all the step results. The results
are shortened first so they don't waste tokens (context compaction). If
there's no key, the step results are shown one after another.

**When it is used.** Automatically for Tier 0 actions and multi-step
requests. A single Tier 1 or Tier 2 question still goes to one model with
tools, as in section 6. The free Smart Agent is simply the harness with paid
models switched off.

### Did it help?

These results come from testing on a simulated GitHub (section 11), with all
79 spreadsheet cases:

| Setup | Each request on a fresh workspace | The sheet run in order |
| --- | --- | --- |
| Old keyword agent | 30% | 34% |
| Trained model, no harness | 63% | 84% |
| **Trained model + harness** | **80%** | **87%** |

The biggest gain is on a fresh workspace: users often ask about a repo they
haven't cloned yet, and the harness clones it by itself.

---

## 10. Tokens and cost

**Tokens** are the units AI companies charge for, roughly ¾ of a word each.
You pay for **input tokens** (what the model reads, including tool results)
and **output tokens** (what it writes), at a price per million tokens.

- For real models the project records the **exact** token counts the
  provider reports, and multiplies them by that model's price
  (`dashboard/usage.py`).
- For the free Smart Agent, tokens are **estimated** and the cost is $0;
  the Details line marks these with "~" and "(estimated)".
- When the harness uses several models in one request, each model's cost is
  added up separately.
- The Analytics window shows totals per model.

### How much more can I use each model?

Every AI company limits how fast you can use its models: so many **requests**
and **tokens per minute**, sometimes per **day**. Go over and the model refuses
until the limit resets. The **Model limits** section of the Analytics window
(`dashboard/limits.py`, `static/js/limits.js`) shows, for every model you have a
key for:

- **each limit as a bar**: "41 of 50 left · full again in 12s";
- **"≈ N more messages now"**: how many more chat messages fit before the
  tightest limit, worked out from how many calls and tokens this model has
  used per message so far;
- **usage today and this month**: calls, tokens and cost;
- **"Paused: rate limit reached · try again in 37s"** when a model just refused.

Where the numbers come from depends on the company:

| Company | Limits shown | Resets |
| --- | --- | --- |
| Anthropic | Your account's real limits, sent with every reply (requests, input and output tokens per minute) | Continuously; the bar shows when it is full again |
| OpenAI | Real limits sent with every reply (requests and tokens) | The countdown OpenAI sends |
| Groq | Real limits sent with every reply: requests **per day**, tokens **per minute** | The countdowns Groq sends |
| Gemini | Gemini doesn't send its limits, so the dashboard counts your calls itself. The limits come from Gemini's own "quota reached" errors (they name the limit), or you type them in from Google AI Studio's Rate limits page | Per-minute limits roll; daily limits at **midnight Pacific time** |
| Ollama | None: it runs on your computer | – |

Real limits appear after a model's first reply. Calls are logged (time, model,
tokens; never the text) to `usage_calls.jsonl` in the dashboard's data folder,
so the counts survive a restart.

**Estimated cost of the 79 spreadsheet requests** with every key saved
(3,000 input and 500 output tokens per call):

| Strategy | Model calls | Estimated cost |
| --- | --- | --- |
| Always the strongest model (Opus) | 156 | $1.72 |
| Router, no harness | 74 | $0.15 |
| **Router + harness** | **70** | **$0.11** |

---

## 11. Testing and measuring

**Automated tests** (`tests/`, 294 tests, run with `python -m pytest`). They
need no API keys and no internet: AI replies and GitHub are replaced by fakes.
They check:

- the safety rules (blocked commands, sandbox, name checks);
- the git tools against a real temporary repository;
- login, encryption and lockout;
- the dashboard refusing other websites;
- the MCP HTTP token;
- routing, fallback, multi-step tool use and progress streaming;
- the trained model, argument reading, the harness's splitting and repairs;
- that the measured scores don't drop.

**Evaluations** (`evals/`):

- `run_router_eval.py` scores tier choice on 50 labelled prompts and estimates
  cost. Report: `docs/reports/router_eval.md`.
- `run_ml_eval.py` compares keyword rules, the trained model and the harness:
  tool choice, arguments, tiers and end-to-end success. Report:
  `docs/reports/ml_eval.md`.
- `sim_backend.py` is a **simulated GitHub and git**. It has the same tools,
  the same error messages and the same safety checks as the real ones, plus a
  small fixed set of repositories. Evaluations can therefore run offline and
  give the same result every time.

**Continuous integration** (`.github/workflows/tests.yml`). Once the code is
on GitHub, every push runs all tests on Python 3.11 and 3.12 and attaches both
evaluation reports to the run.

**Real API check** (`scripts/check_models.py`). This makes two tiny real calls
per saved key to confirm each model still answers. It shows the estimated
cost and asks first.

---

## 12. Where everything lives (file map)

```
git_ops/
├── src/github_ops_mcp/        PART 1: the MCP server
│   ├── server.py                registers the 25 tools; stdio / HTTP (token) mode
│   ├── tools/                   the 25 tools, grouped by topic
│   ├── git_wrapper.py           runs git, only allowed commands
│   ├── gh_wrapper.py            runs gh, only allowed commands
│   ├── sandbox.py               keeps paths inside workspace/
│   ├── validators.py            checks repo and branch names
│   └── config.py                workspace folder, 30 s time limit
│
├── dashboard/                 PART 2: the chat website
│   ├── server.py                web server and /api routes
│   ├── auth.py                  login, sessions, encrypted key storage
│   ├── conversations.py         encrypted chat history
│   ├── usage.py                 token and cost tracking
│   ├── limits.py                each model's rate limits, what's left, when it resets
│   ├── chatbot/
│   │   ├── engine.py              entry point for one message
│   │   ├── router.py              tier → model, fallback chain, tool rounds
│   │   ├── intent.py              the trained model (runs the JSON weights)
│   │   ├── trained/               intent_model.json + intent_embed.json (the weights)
│   │   ├── slots.py               reads tool arguments from text
│   │   ├── harness.py             recursive harness
│   │   ├── directives.py          reads "use X" instructions in a message
│   │   ├── smart_agent.py         free agent and reply formatting
│   │   ├── models.py              model list, tiers, prices
│   │   └── providers.py           talks to Anthropic, OpenAI, Gemini, Groq, Ollama
│   ├── mcp_tools/
│   │   ├── registry.py            the 25 tools and their inputs
│   │   └── runner.py              runs a tool; starts/stops the MCP server
│   └── static/                  the web page (HTML, CSS, JavaScript)
│
├── ml/                        the machine-learning work
│   ├── templates.py             command-style sentence patterns
│   ├── human_templates.py       everyday-language sentence patterns
│   ├── build_dataset.py         makes the training and test files
│   ├── train.py                 trains and compares the three models
│   ├── data/                    train.jsonl, spreadsheet_cases.jsonl, clinc150/
│   └── results.json             scores and chosen settings
│
├── evals/                     measurements (router, model, harness, simulator)
├── tests/                     294 automated tests
├── scripts/                   check_models.py and report generators
├── docs/                      this guide, design docs, reports
├── github_ops_mcp_test_dataset.xlsx   79 hand-written test cases
├── run_dashboard.sh           one command to start the dashboard
├── pyproject.toml             project info and dependencies
└── workspace/                 cloned repositories (not saved in git)
```

---

## 13. How to run it

**You need:** Python 3.11 or newer, git, and the GitHub CLI `gh`, logged in
once with `gh auth login`.

**Start the dashboard:**

```bash
./run_dashboard.sh
```

The first run creates a Python environment and installs everything. Then
open http://127.0.0.1:8501, create your account, and start chatting. API keys
are optional: add them under **Settings** if you want the AI models.

**Use the tools from Claude Desktop instead.** Add the server to Claude
Desktop's config file (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "github-ops": {
      "command": "/path/to/git_ops/.venv/bin/python",
      "args": ["-m", "github_ops_mcp.server", "--stdio"]
    }
  }
}
```

**Other commands:**

```bash
python -m pytest                       # run all tests
python evals/run_router_eval.py        # tier accuracy and cost
python evals/run_ml_eval.py            # trained model + harness results
.venv/bin/python scripts/check_models.py   # check saved API keys (asks first)

pip install -e ".[ml]"                 # only needed to retrain the model
python ml/build_dataset.py && python ml/train.py
```

**Where to get API keys:** Groq (console.groq.com) and Google Gemini
(aistudio.google.com) offer free tiers; OpenAI (platform.openai.com) and
Anthropic (console.anthropic.com) need prepaid credit. Ollama
(ollama.com) runs models on your own computer for free.

---

## 14. Numbers worth remembering

| What | Number |
| --- | --- |
| MCP tools | 25 |
| AI models supported | 7 cloud models from 4 companies, plus local Ollama |
| Training examples | 4,084 (1,542 commands + 1,234 everyday + 1,308 from CLINC150) |
| Tool classes the model knows | 27 (25 tools + `none` + `chat`) |
| Right tool (spreadsheet): trained model vs keyword rules | 90% vs 61% |
| Everyday messages understood: new model vs old model | 90% vs 80% |
| Non-GitHub messages correctly left alone: new vs old | 99.6% vs 52% |
| Right tier (deployed router) vs keyword rules | 92% vs 86% |
| End-to-end success, fresh workspace: harness vs no harness vs old agent | 75% vs 61% vs 30% |
| Estimated cost for 79 requests: harness vs always-Opus | $0.11 vs $1.72 |
| Automated tests | 294 |
| Model speed | about 2 ms per message (0.02 ms for the TF-IDF half alone) |
| Harness limits | depth 2, 6 steps, 10 tool calls, 2 repairs per step |

---

## 15. Honest limits

- **The training sentences and the test sets were written by the same
  person.** Names and sentences were kept apart, but the writing style is
  similar, so real users will probably see lower accuracy than 92%.
- **Small test sets.** With 79 and 50 cases, one case is worth 1.3 and
  2 percentage points.
- **Simulated testing.** The end-to-end results use a simulated GitHub. Real
  data and real errors can differ.
- **The harness's splitting rules were debugged on the spreadsheet's
  failures.** Its end-to-end score is therefore not a fully independent
  measurement. The trained models themselves were never tuned on the tests.
- **Paid models were tested with fake replies.** Real calls need your keys
  (`scripts/check_models.py`).
- **Argument reading uses rules**, not learning.
- **Not built:** independent sub-agents, counting tokens before a call, and
  word-by-word streaming of answers (progress is streamed; the answer arrives
  whole).

---

## 16. Questions an evaluator might ask

**What is new compared with a normal chatbot?**
Three things together: a trained model that picks tools and tiers, routing
that spends money only where reasoning is needed, and a recursive harness that
splits, routes per step and repairs its own failures.

**Where is the trained model, and what data was it trained on?**
The code is in `ml/`, the weights in `dashboard/chatbot/trained/`. It was
trained on 4,084 examples (`ml/data/train.jsonl`): command-style and
everyday-language sentences generated from templates, plus 1,308 real sentences
from the public CLINC150 dataset. It was tested on the 79-case spreadsheet, the
50 router prompts, 122 everyday messages and CLINC150's test split.

**Why not just use a big LLM for everything?**
Cost and speed. A simple listing costs nothing and returns in milliseconds
locally. The same request sent to Opus every time would cost about 30 times
more for these requests (section 10).

**Why logistic regression and not a neural network?**
Both were tried. The simple model scored higher on the tests, runs 50 times
faster and needs no extra libraries. The comparison is in `ml/results.json`
and `docs/reports/ml_eval.md`.

**How do you know the scores aren't inflated?**
- The test sets were never used for training or for choosing settings.
- No test repo name or sentence appears in the training data, and a test
  checks this.
- Settings were chosen by cross-validation that holds out whole templates.
- The known weaknesses are written down in section 15.

**What if the AI tries something dangerous?**
It can't: there's no tool for it, git and `gh` commands are filtered, paths
are locked to the workspace, names are checked, and the harness never retries
safety errors.

**What if an AI provider is down?**
The router tries the next model in the chain and finally the free Smart
Agent, so there is always an answer.

**Can it run without the internet or API keys?**
Without keys, yes: the Smart Agent, the trained model and the harness all
work, and the GitHub tools need only `gh`. The tests and evaluations need no
internet at all.

**How is it different from the original GitHub repository?**
See [`CHANGES_FROM_ORIGINAL.md`](CHANGES_FROM_ORIGINAL.md). The original
had only the MCP server.

---

## 17. Glossary

| Word | Meaning |
| --- | --- |
| **API key** | A secret code from an AI company that lets a program use its models (and bills you) |
| **Balanced accuracy** | Accuracy averaged per class, so small classes count as much as big ones |
| **Branch** | A separate line of work in a git project |
| **Classifier** | A model that puts things into categories (here: which tool, which tier) |
| **Clone** | Download a full copy of a repository |
| **Commit** | One saved change in git's history |
| **Context compaction** | Shortening long tool results before giving them to a model, to save tokens |
| **Cross-validation** | Testing a model on parts of the training data it didn't learn from, several times, to choose settings fairly |
| **Diff** | The exact lines that changed between two versions |
| **Embedding** | A list of numbers that captures the meaning of a sentence (used by the MiniLM model) |
| **Fallback** | Trying the next option when one fails |
| **`gh`** | GitHub's command-line program |
| **Harness** | The program around an AI that controls how a task is done |
| **Issue** | A reported problem or idea on GitHub |
| **LLM** | Large language model: the AI behind chatbots |
| **Logistic regression** | A simple model that adds up learned weights and turns them into probabilities |
| **MCP** | Model Context Protocol: a standard plug between AI apps and tools |
| **Normalise** | Replace names and numbers with placeholders (REPO, PATH, NUM) before the model reads the text |
| **Pull request (PR)** | A proposed change to a GitHub project |
| **Recursive** | Solving a problem by breaking it into smaller versions of itself |
| **Repository (repo)** | A project stored in git / on GitHub |
| **Routing** | Choosing which model answers a message |
| **Sandbox** | A fenced-off folder (`workspace/`) that tools can't escape |
| **scrypt** | A slow, one-way way of storing passwords so they can't be read back |
| **Self-healing** | Recognising a failure and fixing it automatically |
| **Slot filling** | Reading the values a tool needs (repo, branch, number) out of a sentence |
| **Smart Agent** | The project's free, built-in agent that needs no API key |
| **stdio** | A private pipe between two programs on the same computer |
| **Template** | A sentence pattern with blanks, used to generate training examples |
| **TF-IDF** | A way of turning text into numbers: words count more when they are telling and less when they are common |
| **Tier** | How hard a message is: 0 (action), 1 (lookup), 2 (reasoning) |
| **Token** | The unit AI companies charge for, about ¾ of a word |
| **Tool calling** | An AI asking the program to run a tool and give it the result |
| **Workspace** | The `workspace/` folder where repositories are cloned |
