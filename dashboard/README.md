# Dashboard: how it fits together

The dashboard is a web chat app. You sign in, type a message, and a chatbot
answers it using the 25 git/GitHub tools from `src/github_ops_mcp/`.

```
dashboard/
├── server.py          Web server: serves the pages and the /api routes
├── auth.py            Login, sessions, encrypted API-key storage
├── conversations.py   Chat history, encrypted per account
├── usage.py           Token and cost tracking
├── limits.py          Each model's rate limits (from provider headers, or counted for Gemini), what's left, when it resets
├── chatbot/           How a message gets answered
│   ├── engine.py        Entry point: answer one message, record usage
│   ├── router.py        Picks the tier and model, runs up to 3 rounds of tools
│   ├── intent.py        Trained model: which tool and tier a message needs
│   ├── trained/         The trained weights (intent_model.json + intent_embed.json, from ml/train.py)
│   ├── slots.py         Reads tool arguments (repo, branch, number…) from the text
│   ├── harness.py       Recursive harness: split into steps, route each, repair failures
│   ├── directives.py    Reads "use the smart agent / ask Claude / from now on…" in a message
│   ├── models.py        Every model: provider, tier, price
│   ├── providers.py     Talks to Anthropic / OpenAI / Gemini / Groq / Ollama
│   └── smart_agent.py   Free agent: tool from the trained model, Markdown replies
├── mcp_tools/         The chatbot's access to the MCP tools
│   ├── registry.py      The 25 tools and their parameters
│   └── runner.py        Runs a tool; starts/stops the standalone MCP server
└── static/            What runs in the browser
    ├── login.html       Sign-in / create-account page
    ├── index.html       Chat page layout
    ├── style.css        All page styles
    └── js/              Page code, loaded in this order:
        ├── core.js        Session check, page references, shared state, chat history storage
        ├── markdown.js    Safe Markdown rendering
        ├── chat.js        Sending messages, live progress, drawing replies
        ├── sidebar.js     Sidebar and conversation list
        ├── windows.js     Draggable pop-up windows
        ├── analytics.js   Tools catalog and token analytics
        ├── settings.js    API keys, model list, account, MCP server
        └── main.js        Start-up
```

The `js/` files are plain scripts (not modules): they share top-level names,
so a function defined in one can be called from another once the page has
loaded.

## The life of one message

1. **Browser** (`static/js/chat.js`): you press Enter. The page sends your
   text, the model you picked (usually "Auto") and the last few messages to
   `POST /api/chat/stream`.
2. **Server** (`server.py`): checks you are signed in, adds your saved API
   keys (`auth.py`), and calls the chatbot. While it works it streams
   progress back, one JSON line per event ("asking Claude Haiku…",
   "running list_branches…"), which the page shows under the dots.
3. **Engine** (`chatbot/engine.py`): hands the message to the router.
4. **Router** (`chatbot/router.py`) first checks the message for an instruction
   about who should answer ("use the smart agent to …", "from now on use
   Claude"; `chatbot/directives.py`) and for an answer to a question it asked
   earlier ("Which repository?" → "pallets/flask"). Otherwise it asks the
   trained model (`chatbot/intent.py`) which tier the message needs, then
   decides who answers:

   | Tier | Kind of message | Who answers |
   | --- | --- | --- |
   | 0 | Direct commands: clone, list branches, git status | Smart Agent (free) |
   | 1 | Lookups and summaries | Fast model: Groq GPT-OSS, Gemini Flash-Lite, GPT-6 Luna, Claude Haiku |
   | 2 | Debugging, audits, comparisons, "why" questions | Strong model: Claude Opus, GPT-4o, Gemini 3.8 Flash |

   It picks the first model in that tier you have a key for (`chatbot/models.py`).
   No keys means the Smart Agent answers everything. How well this works is
   measured in `evals/` (reports: `docs/reports/router_eval.md`, `docs/reports/ml_eval.md`).

   Tier 0 actions and multi-step requests go to the **recursive harness**
   (`chatbot/harness.py`) instead of one model:
   - it splits the request ("compare a/b and c/d" → one step per repository;
     "clone X and then list its branches" → two steps), and splits each piece
     again if needed;
   - for each step the trained model picks the tool and `chatbot/slots.py`
     reads the arguments, and the tool runs locally for free; a step it can't
     handle goes to a paid model chosen for that step's tier;
   - a failed tool is repaired and retried: a repository that isn't cloned yet
     is cloned, an unknown branch is swapped for the closest real one
     (`main` ↔ `master`), a timeout is retried. Safety errors are not retried;
   - if the request needs reasoning (a comparison, a recommendation), one model
     call writes the answer from the step results; without keys the step
     results are shown as they are.
5. **Model + tools**: the chosen model (via `chatbot/providers.py`) sees the
   tool list (`mcp_tools/registry.py`) and asks for the tools it needs; they
   run (`mcp_tools/runner.py` → `src/github_ops_mcp/`) and the model sees the
   results. It can ask for more tools up to 3 times ("clone X, then list its
   branches"), then writes the answer. The Smart Agent
   (`chatbot/smart_agent.py`) needs no paid model: it is the harness without
   models, with the tool chosen by the trained model (keyword rules when the
   model is unsure).
6. **Fallback**: if a model fails, the next one in the list is tried, ending
   with the Smart Agent, so there is always an answer.
7. **Usage** (`usage.py`): tokens and cost are recorded per model.
8. **Browser**: the reply appears; a "Details" link under it shows the tier,
   model, the harness's steps and repairs, tools used, tokens and cost. The conversation is saved to the
   server (`conversations.py`), encrypted for your account.

## The standalone MCP server

`mcp_tools/runner.py` can also start the MCP server on port 8000 for desktop
AI clients (Settings → Start). The chat doesn't need it, so it isn't started
automatically. Over HTTP it requires a bearer token (Settings → Copy token)
and only accepts local requests.

## Running it

```bash
./run_dashboard.sh
```

Then open http://127.0.0.1:8501. The first visit asks you to create an
account; add API keys under Settings (optional, the Smart Agent needs none).
To confirm the keys work: `.venv/bin/python scripts/check_models.py`.
