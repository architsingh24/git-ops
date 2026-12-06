"""
Smart Agent: the free, no-API-key Tier 0 chatbot.

No paid AI model is involved. For each message (or each step of a multi-step
message) it:
  1. picks the tool with the trained intent model (intent.py), falling back
     to keyword rules when the model is unsure;
  2. reads the arguments (repo, branch, number, ...) from the text (slots.py);
  3. runs the MCP tool and formats the result with a Markdown template.
"""

import json
import re
from typing import Any, Dict, Optional, Tuple

from ..mcp_tools.runner import mcp_manager
from . import intent, slots

# When the trained model is unsure (Prediction.confident is False; the bar
# comes with the model) the keyword rules decide.
UNSUPPORTED_REPLY = (
    "I can't do that here. This assistant only reads repositories: it can search, clone, "
    "pull, switch branches and inspect history, diffs, issues and pull requests, but it "
    "can't push, delete, reset, rebase, merge, or run shell commands."
)

HELP_REPLY = (
    "I'm the free built-in agent, so I can run repository tools but not hold a conversation. "
    "Try something like \"clone owner/repo\", \"show the last 5 commits of owner__repo\" or "
    "\"list open issues on owner/repo\". Add an API key in Settings for general questions."
)

# Start of a reply that asks the user for a missing detail. The router looks
# for it to join the user's answer to the original request.
CLARIFY_PREFIX = "**One more detail:**"
# Start of a reply that offers numbered guesses when the message wasn't
# understood. The router turns a reply of "1" / "the second one" into that option.
CHOICE_PREFIX = "**I'm not sure I understood.**"

# What each tool does, as a request the user could have typed. {repo} is an
# owner/repo, {path} a workspace folder; both are left out when unknown.
OPTION_TEXT = {
    "search_repos": "search GitHub for \"{query}\"",
    "get_repo_info": "show basic info about {repo}", "get_repo_stats": "show stars, forks and issue counts of {repo}",
    "generate_repo_summary": "give a full overview of {repo}", "summarize_readme": "summarize the README of {repo}",
    "get_contributors": "list the top contributors of {repo}", "get_language_breakdown": "show the languages used in {repo}",
    "get_topics": "show the topics of {repo}", "get_license": "show the license of {repo}",
    "get_releases": "list the latest releases of {repo}", "get_default_branch_protection": "check if {repo}'s default branch is protected",
    "get_commit_activity": "show weekly commit activity of {repo}", "get_network_info": "show forks and watchers of {repo}",
    "clone_repo": "clone {repo}", "pull_latest": "pull the latest changes in {path}",
    "list_branches": "list the branches of {path}", "checkout_branch": "switch branches in {path}",
    "list_commits": "show the recent commits of {path}", "get_file_history": "show the history of a file in {path}",
    "get_status": "show uncommitted changes and the current branch of {path}", "get_diff": "show the diff in {path}",
    "compare_branches": "compare two branches of {path}", "list_open_issues": "list open issues on {repo}",
    "list_pull_requests": "list open pull requests on {repo}", "get_pr_diff": "show the diff of a pull request on {repo}",
}


def option_text(tool: str, text: str, context: Dict[str, Any]) -> str:
    """A runnable request for `tool`, with the repository from the message if there is one."""
    repo = slots.find_owner_repo(text) or context.get("last_repo")
    path = slots.find_repo_path(text, context)
    out = OPTION_TEXT[tool].format(repo=repo or "a repository", path=path or "a cloned repository",
                                   query=slots.find_query(text))
    return out.replace(" of a repository", "").replace(" on a repository", "").replace(" in a cloned repository", "")


def suggest(pred, text: str, context: Dict[str, Any]) -> Optional[str]:
    """Numbered guesses for a message the trained model is unsure about."""
    tools = [t for t, p in pred.tool_top if t in OPTION_TEXT and p >= 0.08][:3]
    if not tools:
        return None
    lines = [f"**{i}.** {option_text(t, text, context)}" for i, t in enumerate(tools, 1)]
    return (f"{CHOICE_PREFIX} Did you mean:\n\n" + "\n".join(lines)
            + "\n\nReply with a number, or say it another way.")


def picked_option(answer: str, reply: str) -> Optional[str]:
    """The option chosen by "2" / "the second one" / "yes" after a CHOICE_PREFIX reply."""
    if not reply.startswith(CHOICE_PREFIX):
        return None
    options = re.findall(r"^\*\*(\d)\.\*\* (.+)$", reply, re.M)
    a = answer.strip().lower().strip(" .!")
    words = {"first": "1", "second": "2", "third": "3", "one": "1", "two": "2", "three": "3"}
    m = re.fullmatch(r"(?:option\s*|number\s*|no\.?\s*|#)?(\d)|(?:the\s+)?(first|second|third)(?:\s+one)?|(one|two|three)", a)
    if m:
        n = m.group(1) or words.get(m.group(2) or m.group(3))
        return next((text for k, text in options if k == n), None)
    if a in ("yes", "yeah", "yep", "sure", "ok", "okay") and len(options) == 1:
        return options[0][1]
    return None

CAPABILITIES = (
    "Here's what I can do for free, without any API key:\n\n"
    "- **Find repositories:** \"search for rust web servers\"\n"
    "- **Look up a repository:** stars, contributors, languages, license, releases, README "
    "(\"who contributes to pallets/flask?\")\n"
    "- **Work with a local copy:** clone, pull, branches, commits, status, diffs "
    "(\"clone pallets/flask and show the last 5 commits\")\n"
    "- **Issues and pull requests:** \"open bug issues on cli/cli\", \"diff of PR #12 on owner/repo\"\n\n"
    "You can also tell me who should answer: \"use the smart agent\", \"ask Claude\", "
    "\"use Gemini from now on\" or \"go back to auto\"."
)


SMALL_TALK = re.compile(
    r"^\W*(hi|hello|hey|yo|good (morning|afternoon|evening)|thanks|thank you|thx|cheers|great|perfect|nice|"
    r"awesome|ok(ay)?|cool|bye|goodbye|see you|help|who are you|what are you|what can you do|"
    r"which model|what model|how does this work|how do i use)\b", re.I)


def is_small_talk(text: str) -> bool:
    """Greetings, thanks, "help", "who are you": short messages with no task in them."""
    return len(text.split()) <= 8 and bool(SMALL_TALK.search(text.strip()))


def chat_reply(text: str) -> str:
    """A short, friendly answer to small talk when no AI model is available."""
    t = text.lower().strip(" !?.")
    if re.search(r"\b(thanks|thank you|thx|cheers|great|perfect|nice|awesome)\b", t):
        return "You're welcome! Anything else you'd like me to look up?"
    if re.search(r"^(hi|hello|hey|yo|good (morning|afternoon|evening))\b", t):
        return "Hi! I'm GitOps AI. " + CAPABILITIES
    if re.search(r"\b(who are you|what are you|which model|what model|are you (an? )?(ai|bot|gpt|claude|gemini))\b", t):
        return ("I'm the **Smart Agent**: the free, built-in part of GitOps AI. I don't use an AI model; "
                "a small trained classifier works out which tool you need, and I run it on your computer. "
                "With an API key saved in Settings, harder questions go to a model such as Claude or Gemini.\n\n"
                + CAPABILITIES)
    if re.search(r"\b(help|what can you do|how do i use|how does this work|commands|examples?)\b", t):
        return CAPABILITIES
    if re.search(r"\b(bye|goodbye|see you)\b", t):
        return "Bye! Your conversation is saved in the sidebar."
    return ("That sounds like a general question, and I'm the free agent without an AI model, so I can't "
            "answer it well. Add a key in **Settings** (Groq and Gemini have free tiers) and ask again, "
            "or ask me to run something on a repository.\n\n" + CAPABILITIES)

TITLES = {
    "get_repo_info": "Repository info", "get_topics": "Topics", "get_license": "License",
    "get_default_branch_protection": "Default branch protection", "get_commit_activity": "Commit activity",
    "get_network_info": "Forks", "pull_latest": "Pull latest", "checkout_branch": "Switch branch",
    "get_status": "Working tree status", "compare_branches": "Branch comparison",
}


class BuiltInSmartAgent:
    """
    Intelligent built-in parser and agent that maps natural language queries
    to any of the 25 MCP tools without needing external API keys.
    """

    @staticmethod
    def extract_owner_repo(text: str) -> Optional[str]:
        # Matches patterns like 'facebook/react', 'vercel/next.js', 'NityaShukla25/github-ops-mcp'
        match = re.search(r"\b([a-zA-Z0-9_\-\.]+/[a-zA-Z0-9_\-\.]+)\b", text)
        if match:
            candidate = match.group(1).strip()
            # Avoid matching common file extensions or URLs
            if not candidate.endswith((".py", ".js", ".md", ".json", ".txt")):
                return candidate
        return None

    @staticmethod
    def extract_repo_path(text: str) -> str:
        # Check if an existing cloned repo is referenced
        status = mcp_manager.get_status()
        cloned = status.get("cloned_repos", [])
        for c in cloned:
            if c.lower() in text.lower():
                return c
            # check unescaped name e.g. "octocat/Hello-World" -> "octocat__Hello-World"
            clean = c.replace("__", "/")
            if clean.lower() in text.lower():
                return c

        # If user explicitly specified owner/repo, convert to owner__repo
        owner_repo = BuiltInSmartAgent.extract_owner_repo(text)
        if owner_repo:
            return owner_repo.replace("/", "__")

        # Fallback to first cloned repo if available
        if cloned:
            return cloned[0]
        return "repo"

    # ------------------------------------------------------------ planning
    @classmethod
    def plan_keywords(cls, prompt: str) -> Tuple[Optional[str], Dict[str, Any]]:
        """The original keyword rules: (tool, arguments) for a message.

        Kept as the fallback when the trained model is unsure or missing, and
        as the baseline the trained model is compared with (evals/run_ml_eval.py).
        """
        p = prompt.lower().strip()
        owner_repo = cls.extract_owner_repo(prompt)
        repo_path = cls.extract_repo_path(prompt)

        if any(w in p for w in ["summary", "summarize", "overview", "dossier", "briefing", "tell me about"]):
            if "readme" in p:
                return "summarize_readme", {"owner_repo": owner_repo or "facebook/react"}
            return "generate_repo_summary", {"owner_repo": owner_repo or "modelcontextprotocol/python-sdk"}
        if any(w in p for w in ["search", "find repos", "look for repos", "explore"]):
            q = re.sub(
                r"^(can you\s+)?(search for|search|find repos about|find repositories about|find repos|find repositories|find|explore|look for)\s*",
                "", prompt, flags=re.IGNORECASE).strip()
            q = re.sub(r"^(repositories about|repos about|repositories for|repos for|projects on|projects about|repos)\s*",
                       "", q, flags=re.IGNORECASE).strip()
            return "search_repos", {"query": q or "mcp", "limit": 5}
        if "clone" in p:
            return "clone_repo", {"owner_repo": owner_repo or "octocat/Hello-World"}
        if "pull" in p and "pull request" not in p:
            return "pull_latest", {"repo_path": repo_path}
        if any(w in p for w in ["commit", "log", "history"]):
            if "file" in p:
                return "get_file_history", {"repo_path": repo_path, "filepath": "README.md"}
            m = re.search(r"\b(\d+)\s*commits?", p)
            return "list_commits", {"repo_path": repo_path, "n": int(m.group(1)) if m else 5}
        if "branch" in p:
            if "checkout" in p or "switch" in p:
                m = re.search(r"(checkout|switch to)\s+([a-zA-Z0-9_\-\.]+)", p)
                return "checkout_branch", {"repo_path": repo_path, "branch": m.group(2) if m else "main"}
            if "compare" in p:
                return "compare_branches", {"repo_path": repo_path, "branch_a": "main", "branch_b": "dev"}
            if "protect" in p:
                return "get_default_branch_protection", {"owner_repo": owner_repo or "facebook/react"}
            return "list_branches", {"repo_path": repo_path}
        if any(w in p for w in ["status", "diff", "changes", "modified"]):
            if "diff" in p:
                if "pr" in p or "pull request" in p:
                    m = re.search(r"#?(\d+)", p)
                    return "get_pr_diff", {"owner_repo": owner_repo or "modelcontextprotocol/python-sdk",
                                           "pr_number": int(m.group(1)) if m else 1}
                return "get_diff", {"repo_path": repo_path}
            return "get_status", {"repo_path": repo_path}
        if any(w in p for w in ["issue", "pr", "pull request"]):
            target = owner_repo or "facebook/react"
            if "issue" in p:
                return "list_open_issues", {"owner_repo": target}
            return "list_pull_requests", {"owner_repo": target}
        if "contributor" in p:
            return "get_contributors", {"owner_repo": owner_repo or "facebook/react", "limit": 10}
        if any(w in p for w in ["language", "languages", "tech stack"]):
            return "get_language_breakdown", {"owner_repo": owner_repo or "facebook/react"}
        if "license" in p:
            return "get_license", {"owner_repo": owner_repo or "facebook/react"}
        if "release" in p:
            return "get_releases", {"owner_repo": owner_repo or "facebook/react", "limit": 5}
        if any(w in p for w in ["stat", "stars", "forks", "info"]):
            return "get_repo_stats", {"owner_repo": owner_repo or "facebook/react"}
        if owner_repo:
            return "get_repo_info", {"owner_repo": owner_repo}
        return "search_repos", {"query": prompt, "limit": 5}

    @classmethod
    def plan(cls, prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Choose the tool and its arguments for one message (or one step).

        The trained intent model (intent.py) picks the tool; slots.py reads the
        arguments from the text. If the model is missing, unsure, or an
        argument can't be found, the keyword rules decide instead.
        """
        context = dict(context or {})
        context.setdefault("cloned", mcp_manager.get_status().get("cloned_repos", []))
        pred = intent.predict(prompt)
        if pred and pred.confident:
            if pred.tool in (intent.NO_TOOL, intent.CHAT):
                return {"tool": None, "kind": pred.tool, "args": {}, "source": "model",
                        "confidence": pred.tool_conf}
            args, missing = slots.extract_args(pred.tool, prompt, context)
            if not missing:
                return {"tool": pred.tool, "args": args, "source": "model", "confidence": pred.tool_conf}
        tool, args = cls.plan_keywords(prompt)
        return {"tool": tool, "args": args, "source": "keywords",
                "confidence": pred.tool_conf if pred else None}

    @classmethod
    def plan_and_execute(cls, prompt: str, context: Optional[Dict[str, Any]] = None
                         ) -> Tuple[str, Optional[str], Dict[str, Any], Any]:
        """Plan, run the tool and format the reply.

        Returns (reply, tool_name, tool_args, tool_result).
        """
        plan = cls.plan(prompt, context)
        if plan["tool"] is None:
            reply = chat_reply(prompt) if plan.get("kind") == intent.CHAT else UNSUPPORTED_REPLY
            return reply, None, {}, None
        res = mcp_manager.execute_tool(plan["tool"], plan["args"])
        return cls.respond(plan["tool"], plan["args"], res), plan["tool"], plan["args"], res

    @classmethod
    def respond(cls, tool: str, args: Dict[str, Any], res: Dict[str, Any]) -> str:
        """Format a tool result as Markdown."""
        target = args.get("owner_repo") or args.get("repo_path") or ""
        if tool == "search_repos":
            return cls.format_search_response(args.get("query", ""), res)
        if tool == "generate_repo_summary":
            return cls.format_summary_response(target, res)
        if tool == "summarize_readme":
            return cls.format_readme_response(target, res)
        if tool == "clone_repo":
            return cls.format_clone_response(target, res)
        if tool in ("list_commits", "get_file_history"):
            return cls.format_commits_response(target, res, tool)
        if tool == "list_branches":
            return cls.format_branches_response(target, res)
        if tool == "get_contributors":
            return cls.format_contributors_response(target, res)
        if tool == "get_language_breakdown":
            return cls.format_languages_response(target, res)
        if tool == "get_releases":
            return cls.format_releases_response(target, res)
        if tool == "get_repo_stats":
            return cls.format_stats_response(target, res)
        if tool == "list_open_issues":
            return cls.format_issues_response(target, res)
        if tool == "list_pull_requests":
            return cls.format_prs_response(target, res)
        if tool in ("get_diff", "get_pr_diff"):
            title = f"PR #{args.get('pr_number')} diff for `{target}`" if tool == "get_pr_diff" else f"Diff for `{target}`"
            if not res.get("ok", True):
                return f"### {title}\n\n{res.get('error')}"
            text = (res.get("data") or {}).get("diff_text") or "No differences."
            return f"### {title}\n\n```diff\n{text[:3000]}\n```"
        title = TITLES.get(tool, tool.replace("_", " ").capitalize())
        body = res.get("data") if res.get("ok", True) else {"error": res.get("error")}
        return f"### {title} · `{target}`\n\n```json\n{json.dumps(body, indent=2, default=str)}\n```"

    # --- Formatting helpers for rich markdown outputs ---
    @staticmethod
    def format_search_response(query: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        if not data or not isinstance(data, list):
            return f"No repositories found matching **'{query}'**.\n\nError: {res.get('error')}"
        
        md = [f"### GitHub Repositories for: *\"{query}\"*\n"]
        for idx, item in enumerate(data, 1):
            name = item.get("full_name") or item.get("name") or "Unknown"
            desc = item.get("description") or "No description provided."
            stars = item.get("stars", 0)
            url = item.get("url") or f"https://github.com/{name}"
            md.append(f"{idx}. **[{name}]({url})** · {stars:,} stars\n   > {desc}\n")
        return "\n".join(md)

    @staticmethod
    def plain_text_snippet(markdown: str, limit: int = 280) -> str:
        """First readable sentence(s) of a README, without badges, links or markup."""
        text = re.sub(r"<[^>]+>", " ", markdown)                          # HTML tags
        text = re.sub(r"(?m)^\s*#+ .*$", " ", text)                     # headings (usually the title)
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)                 # images / badges
        text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", text)     # linked badges
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)              # links -> their text
        text = re.sub(r"&[a-z]+;|&#\d+;", " ", text)                       # entities
        text = re.sub(r"(?m)^\s*(#+|>|[-*]|\d+\.)\s*", "", text)            # heading/list/quote markers
        text = re.sub(r"[`*_|]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) <= limit:
            return text
        cut = text[:limit].rsplit(" ", 1)[0]
        return cut.rstrip(",.;:") + "…"

    @staticmethod
    def format_summary_response(owner_repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        if not data:
            return f"Could not generate summary for **{owner_repo}**: {res.get('error')}"

        stats = data.get("stats") or {}

        def num(v):
            return f"{v:,}" if isinstance(v, int) else "N/A"

        stars = num(stats.get("stars"))
        forks = num(stats.get("forks"))
        open_issues = num(stats.get("open_issues"))
        license_info = data.get("license") or "Not specified"
        topics = ", ".join([f"`{t}`" for t in data.get("topics", [])]) or "None"
        languages = data.get("languages", {})
        top_langs = ", ".join([f"**{k}** ({v:.1f}%)" if isinstance(v, (int, float)) else f"**{k}**" for k, v in list(languages.items())[:4]]) or "None listed"
        contributors = data.get("contributors", [])
        top_contribs = ", ".join([c.get("username") or c.get("login") or "?" for c in contributors[:5]]) or "None"
        latest_rel = data.get("latest_release") or {}
        rel_tag = latest_rel.get("tag") or latest_rel.get("name") or "None"

        about = BuiltInSmartAgent.plain_text_snippet(data.get("readme_summary_text") or "")

        lines = [
            f"### Summary of `{owner_repo}`",
            "",
            f"{about}" if about else "",
            "",
            f"- **Stars** {stars} · **Forks** {forks} · **Open issues** {open_issues}",
            f"- **License** {license_info} · **Latest release** {rel_tag}",
            f"- **Languages** {top_langs}",
            f"- **Topics** {topics}",
            f"- **Top contributors** {top_contribs}",
        ]
        return "\n".join(l for l in lines if l is not None)

    @staticmethod
    def format_clone_response(owner_repo: str, res: Dict[str, Any]) -> str:
        if res.get("ok"):
            data = res.get("data") or {}
            path = data.get("repo_path") or f"workspace/{owner_repo.replace('/', '__')}"
            return f"""### Repository Successfully Cloned!

- **Repository**: `{owner_repo}`
- **Sandboxed Path**: `{path}`

You can now ask about its branches, commits, diffs or status.
"""
        return f"### Clone Failed\n\nCould not clone `{owner_repo}`: {res.get('error')}"

    @staticmethod
    def format_commits_response(repo: str, res: Dict[str, Any], tool: str) -> str:
        commits = (res.get("data") or {}).get("commits") or []
        if not commits:
            return f"### Commit History for `{repo}`\n\nNo commits found or error occurred: {res.get('error')}"

        md = [f"### Recent Commits for `{repo}`\n"]
        for c in commits:
            sha = (c.get("hash") or "")[:7]
            msg = c.get("message", "No message").split("\n")[0]
            author = c.get("author", "Unknown")
            date = c.get("date", "")
            md.append(f"- [`{sha}`] **{msg}** *(by {author} on {date})*")
        return "\n".join(md)

    @staticmethod
    def format_branches_response(repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        if not data:
            return f"### Branches for `{repo}`\n\nError: {res.get('error')}"
        current = data.get("current", "unknown")
        all_branches = data.get("branches", [])
        local = [b for b in all_branches if not b.startswith("remotes/")]
        remote = [b.removeprefix("remotes/") for b in all_branches if b.startswith("remotes/")]

        md = [f"### Branches for `{repo}`\n", f"**Current branch**: `{current}`\n"]
        md.append("**Local Branches:** " + (", ".join([f"`{b}`" for b in local]) or "None"))
        md.append("**Remote Branches (sample):** " + (", ".join([f"`{b}`" for b in remote[:8]]) or "None"))
        return "\n".join(md)

    @staticmethod
    def format_contributors_response(repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        contribs = data.get("contributors", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        if not contribs:
            return f"### Contributors for `{repo}`\n\nNo contributors data: {res.get('error')}"

        md = [f"### Top Contributors for `{repo}`\n"]
        for idx, c in enumerate(contribs[:10], 1):
            login = c.get("username") or c.get("login") or "User"
            commits = c.get("contributions") or c.get("commits") or "N/A"
            md.append(f"{idx}. **{login}** — `{commits}` commits")
        return "\n".join(md)

    @staticmethod
    def format_languages_response(repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        langs = data.get("languages", {}) if isinstance(data, dict) else (data if isinstance(data, dict) else {})
        if not langs:
            return f"### Languages for `{repo}`\n\nError: {res.get('error')}"

        md = [f"### Language Breakdown for `{repo}`\n"]
        for lang, pct in langs.items():
            val = f"{pct:.1f}%" if isinstance(pct, (int, float)) else str(pct)
            md.append(f"- **{lang}**: `{val}`")
        return "\n".join(md)

    @staticmethod
    def format_releases_response(repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        releases = data.get("releases", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        if not releases:
            return f"### Recent Releases for `{repo}`\n\nNo releases found."

        md = [f"### Recent Releases for `{repo}`\n"]
        for r in releases[:5]:
            tag = r.get("tag") or r.get("name") or "Release"
            published = r.get("published_at") or r.get("created_at") or ""
            md.append(f"- **{tag}** — Published: `{published}`")
        return "\n".join(md)

    @staticmethod
    def format_stats_response(repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data")
        if not data:
            return f"### Repository Stats: `{repo}`\n\nError: {res.get('error')}"

        def num(key):
            v = data.get(key)
            return f"{v:,}" if isinstance(v, int) else "N/A"

        return f"""### Repository Stats: `{repo}`

- **Stars**: `{num('stars')}`
- **Forks**: `{num('forks')}`
- **Watchers**: `{num('watchers')}`
- **Open Issues**: `{num('open_issues')}`
- **Open Pull Requests**: `{num('open_prs')}`
"""

    @staticmethod
    def format_issues_response(repo: str, res: Dict[str, Any]) -> str:
        data = (res.get("data") or {}).get("issues") or []
        if not data:
            return f"### Issues for `{repo}`\n\nNo open issues found or error: {res.get('error')}"

        md = [f"### Open Issues for `{repo}`\n"]
        for issue in data[:6]:
            num = issue.get("number")
            title = issue.get("title", "")
            url = issue.get("url") or f"https://github.com/{repo}/issues/{num}"
            md.append(f"- **[#{num}]({url})**: {title}")
        return "\n".join(md)

    @staticmethod
    def format_prs_response(repo: str, res: Dict[str, Any]) -> str:
        data = (res.get("data") or {}).get("prs") or []
        if not data:
            return f"### Pull Requests for `{repo}`\n\nNo pull requests found or error: {res.get('error')}"

        md = [f"### Open Pull Requests for `{repo}`\n"]
        for pr in data[:6]:
            num = pr.get("number")
            title = pr.get("title", "")
            url = pr.get("url") or f"https://github.com/{repo}/pull/{num}"
            author_login = pr.get("author") or "unknown"
            checks = pr.get("checks_status", "none")
            md.append(f"- **[#{num}]({url})**: {title} *(by {author_login}, checks: {checks})*")
        return "\n".join(md)

    @staticmethod
    def format_readme_response(repo: str, res: Dict[str, Any]) -> str:
        data = res.get("data") or {}
        text = data.get("readme_text") or str(data)
        snippet = text[:2000]
        return f"### README: `{repo}`\n\n{snippet}\n\n*(Truncated for readability)*"
