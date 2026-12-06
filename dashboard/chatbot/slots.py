"""
Read a tool's arguments from the message text ("slot filling").

The trained model (intent.py) decides *which* tool to run; this module finds
the values it needs: repository, workspace folder, branch names, a number,
a file, an issue label, a PR number or a search query. It uses regular
expressions plus a little context (the repository mentioned in an earlier
step, the repositories already cloned).

    extract_args("list_commits", "show the last 3 commits of acme__demo", {})
    -> ({"repo_path": "acme__demo", "n": 3}, [])

Returns (arguments, missing): `missing` lists required arguments that
couldn't be found, so the caller can fall back or ask.

Invalid values are passed through on purpose ("Get info on facebook-react"
-> owner_repo="facebook-react"): the tools' own validators reject them with a
clear error, which is what the user should see.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from ..mcp_tools.registry import TOOL_REGISTRY

URL = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?(?:[/?#]|$)", re.I)
OWNER_REPO = re.compile(r"(?<![\w./-])([A-Za-z0-9][\w.-]*/[\w.-]+)(?![\w/])")
WORKSPACE_DIR = re.compile(r"\b([\w.-]+__[\w.-]+)\b")
PATHLIKE = re.compile(r"(?<!\S)(\.{1,2}/[\w./-]*|/[\w./-]+)")
QUOTED = re.compile(r"['\"‘’“”]([^'\"‘’“”]+)['\"‘’“”]")
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "a": 1, "an": 1, "single": 1}
FILE_RE = re.compile(r"(?<![\w/])((?:\.{1,2}/)*[\w.-]+(?:/[\w.-]+)*\.\w{1,6}|README|LICENSE|Makefile|Dockerfile)\b")
FILE_EXT_RE = re.compile(r"\.(py|js|ts|rs|go|rb|md|txt|json|ya?ml|toml|cfg|ini|lock|sh|java|c|h|cpp|html|css)$", re.I)
BRANCH = r"([\w./~^-]+|'[^']+'|\"[^\"]+\")"
STOP = {"the", "a", "an", "this", "that", "my", "its", "it", "repo", "repository", "branch", "github",
        "against", "with", "and", "vs", "versus", "to"}
# Words joined by "/" that are ordinary English, not owner/repo.
SLASH_WORDS = {"ahead/behind", "and/or", "either/or", "yes/no", "on/off", "true/false", "read/write",
               "input/output", "pros/cons", "client/server", "frontend/backend", "he/she", "his/her"}


def _unquote(s: str) -> str:
    return s.strip().strip("'\"‘’“”")


def find_owner_repo(text: str) -> Optional[str]:
    m = URL.search(text)
    if m:
        return m.group(1)
    q = QUOTED.search(text)
    if q and "/" in q.group(1) and not WORKSPACE_DIR.search(q.group(1)):
        return q.group(1)  # passed as written; the validator decides
    for m in OWNER_REPO.finditer(text):
        cand = m.group(1).rstrip(".,;:?!")
        if FILE_EXT_RE.search(cand) or cand.startswith("origin/") or cand.count("/") != 1:
            continue
        if cand.lower() in SLASH_WORDS:
            continue
        before = text[:m.start(1)].lower()
        if re.search(r"\b(branch|branches|checkout|onto|switch to|go to|back to|move to)\s+$", before):
            continue  # "new branch feature/login" is a branch, not a repo
        return cand
    m = WORKSPACE_DIR.search(text)
    if m:
        return m.group(1).replace("__", "/", 1)
    return None


def find_loose_repo(text: str) -> Optional[str]:
    """A repo-ish word that isn't owner/repo ("facebook-react", 'not a repo')."""
    q = QUOTED.search(text)
    if q:
        return q.group(1)
    m = re.search(r"\b(?:repo|repository|on|of|for|clone)\s+(?:the\s+repo\s+)?([\w.-]*[-_.][\w.-]*)\s*[?.!]*$", text, re.I)
    return m.group(1) if m else None


def find_repo_path(text: str, context: Dict[str, Any]) -> Optional[str]:
    m = WORKSPACE_DIR.search(text)
    if m:
        return m.group(1)
    m = PATHLIKE.search(text)
    if m and not FILE_EXT_RE.search(m.group(1)):
        return m.group(1)  # "../../etc": passed through, the sandbox rejects it
    cloned = context.get("cloned") or []
    low = text.lower()
    for c in cloned:
        if c.lower() in low or c.replace("__", "/", 1).lower() in low:
            return c
    repo = find_owner_repo(text)
    if repo and "/" in repo:
        return repo.replace("/", "__", 1)
    if context.get("last_repo"):
        return context["last_repo"].replace("/", "__", 1)
    if len(cloned) == 1:
        return cloned[0]
    return None


def find_count(text: str) -> Optional[int]:
    low = text.lower()
    m = re.search(r"\b(?:last|latest|top|first|recent|show|list|get|give me)\s+(\d+)\b", low) \
        or re.search(r"\b(\d+)\s+(?:most\s+recent\s+|latest\s+|last\s+|top\s+)?(?:commits?|releases?|contributors?|forks?|repos?|repositories|projects?|results?|items?)\b", low)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(?:just|only)?\s*(one|two|three|four|five|six|seven|eight|nine|ten|a single|single)\s+(?:repo|repository|project|commit|release|result|contributor|fork)s?\b", low)
    if m:
        return NUMBER_WORDS[m.group(1).split()[-1]]
    if re.search(r"\b(the\s+)?(latest|last|most recent)\s+(commit|release)\b(?!s)", low):
        return 1
    return None


def find_two_refs(text: str) -> Optional[Tuple[str, str]]:
    patterns = [
        rf"\bbetween\s+{BRANCH}\s+and\s+{BRANCH}",
        rf"\b{BRANCH}\s+(?:against|vs\.?|versus|compared to|compared with|with|and|to)\s+{BRANCH}",
        rf"\bdiff\s+{BRANCH}\s+{BRANCH}",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, re.I):
            a, b = _unquote(m.group(1)), _unquote(m.group(2))
            if a.lower() in STOP or b.lower() in STOP or a.lower() in ("compare", "diff", "is", "far"):
                continue
            # "master with a branch called 'x y'"
            called = re.search(r"branch (?:called|named)\s+" + BRANCH, text[m.start(2):], re.I)
            if called and b.lower() == "a":
                b = _unquote(called.group(1))
            return a, b
    m = re.search(rf"\b(?:compare|diff)\s+{BRANCH}\s+(?:with|against|and|to)\s+(?:a\s+branch\s+(?:called|named)\s+)?{BRANCH}", text, re.I)
    if m and _unquote(m.group(2)).lower() not in STOP:
        return _unquote(m.group(1)), _unquote(m.group(2))
    return None


def find_branch(text: str) -> Optional[str]:
    q = QUOTED.search(text)
    if q:
        return q.group(1)
    for pat in (
        r"\b(?:new\s+)?branch\s+(?:called|named)\s+([\w./-]+)",
        r"\b(?:switch|go|move|change)\s+(?:back\s+)?to\s+(?:the\s+)?(?:a\s+new\s+branch\s+|new\s+branch\s+|branch\s+)?([\w./-]+)",
        r"\b(?:checkout|check out)\s+(?:the\s+)?(?:branch\s+)?(?:-b\s+)?([\w./-]+)",
        r"\b(?:create|make)\s+(?:and\s+switch\s+to\s+)?(?:a\s+)?(?:new\s+)?branch\s+([\w./-]+)",
        r"\bbranch\s+([\w./-]+)",
    ):
        m = re.search(pat, text, re.I)
        if m and m.group(1).lower() not in STOP | {"to", "and", "in", "called", "named"}:
            return m.group(1).rstrip(".,;:?!")
    return None


def find_query(text: str) -> str:
    q = QUOTED.search(text)
    if q:
        return q.group(1)
    t = text.strip().rstrip("?.!")
    t = re.sub(r"^(hey,?\s+|please\s+|pls\s+|can you\s+|could you\s+|would you\s+|help me\s+|i want to\s+|quickly\s+)+", "", t, flags=re.I)
    t = re.sub(r"^(search|find|look for|discover|show|list|give me|get)\s+(me\s+)?(github\s+)?(for\s+)?", "", t, flags=re.I)
    t = re.sub(r"^(the\s+)?(top\s+\d+\s+|\d+\s+|just\s+one\s+|one\s+|a\s+few\s+|some\s+|popular\s+|good\s+)*", "", t, flags=re.I)
    t = re.sub(r"^(github\s+)?(repositories|repos|repo|projects|project|libraries)\s+(about|for|on|related to|that do|with)\s+", "", t, flags=re.I)
    t = re.sub(r"\s+(on|in|from)\s+github$", "", t, flags=re.I)
    t = re.sub(r"\s+(repositories|repos|projects)$", "", t, flags=re.I)
    t = re.sub(r"\s+(for me|please|thanks)$", "", t, flags=re.I)
    return t.strip() or text.strip()


SORT_WORDS = [
    ("stars", r"\b(?:with\s+(?:the\s+)?)?(?:most|highest|maximum|max|top|biggest)\s+(?:number\s+of\s+)?(?:stars?|starred)\b"
              r"|\bmost[\s-]+(?:starred|popular)\b|\bsorted\s+by\s+stars?\b|\bby\s+stars?\b|\bpopularity\b"),
    ("forks", r"\b(?:with\s+(?:the\s+)?)?(?:most|highest)\s+(?:forks|forked)\b|\bmost[\s-]+forked\b|\bsorted\s+by\s+forks\b"),
    ("updated", r"\b(?:most\s+)?recently\s+updated\b|\bsorted\s+by\s+(?:update|updated|date)\b"),
]


def find_sort(text: str) -> Tuple[Optional[str], str]:
    """("stars", text without "most stars") for "repos with the most stars"."""
    for sort, pat in SORT_WORDS:
        if re.search(pat, text, re.I):
            return sort, re.sub(r"\s{2,}", " ", re.sub(pat, " ", text, flags=re.I)).strip()
    return None, text


def find_label(text: str) -> Optional[str]:
    m = re.search(r"\b(?:labell?ed|with (?:the )?label|tagged)\s+(?:as\s+)?(['\"][^'\"]+['\"]|[\w-]+)", text, re.I)
    if m:
        return _unquote(m.group(1))
    m = re.search(r"\b(?:open\s+)?([\w-]+)\s+(?:issues|bugs|tickets)\b", text, re.I)
    if m and m.group(1).lower() not in {"open", "the", "all", "any", "list", "show", "of", "latest", "recent", "new",
                                        "closed", "github", "some", "my", "check", "get", "find", "see", "view",
                                        "its", "their", "and", "about", "summarize", "summarise", "count"}:
        return m.group(1).lower()
    return None


def find_filepath(text: str) -> Optional[str]:
    m = re.search(r"\b(?:history of|log for|changed|modified|touched|of)\s+((?:\.{1,2}/)*[\w./-]+)\s+(?:in|of|on|from)\b", text, re.I)
    if m and not WORKSPACE_DIR.fullmatch(m.group(1)):
        return m.group(1)
    for m in FILE_RE.finditer(text):
        if not WORKSPACE_DIR.fullmatch(m.group(1)) and "/" not in m.group(1)[:1]:
            return m.group(1)
    return None


def find_pr_number(text: str) -> Optional[int]:
    m = re.search(r"(?:#|\b(?:pr|pull request)\s*#?\s*)(\d+)", text, re.I)
    return int(m.group(1)) if m else None


def extract_args(tool: str, text: str, context: Optional[Dict[str, Any]] = None
                 ) -> Tuple[Dict[str, Any], List[str]]:
    """Arguments for `tool` found in `text`, and the required ones still missing."""
    context = context or {}
    params = TOOL_REGISTRY[tool]["params"]
    args: Dict[str, Any] = {}

    if "owner_repo" in params:
        repo = find_owner_repo(text) or find_loose_repo(text) or context.get("last_repo")
        if repo:
            args["owner_repo"] = repo
    if "repo_path" in params:
        path = find_repo_path(text, context)
        if path:
            args["repo_path"] = path
    if "query" in params:
        sort, rest = find_sort(text)
        args["query"] = find_query(rest)
        if sort:
            args["sort"] = sort
            if not re.search(r"\w", re.sub(r"\b(?:repos?|repositories|projects?|github|on|in|the|with|of|all)\b", "", args["query"], flags=re.I)):
                args["query"] = "stars:>1000"  # "the most starred repos": anything popular
    if "limit" in params or "n" in params:
        n = find_count(text)
        if n is not None:
            args["limit" if "limit" in params else "n"] = n
    if tool == "checkout_branch":
        branch = find_branch(text)
        if branch:
            args["branch"] = branch
        args["create_new"] = bool(re.search(r"\b(create|new branch|make (a )?(new )?branch)\b", text, re.I))
    if tool in ("get_diff", "compare_branches"):
        refs = find_two_refs(text)
        if refs:
            keys = ("base", "head") if tool == "get_diff" else ("branch_a", "branch_b")
            args.update(dict(zip(keys, refs)))
    if tool == "get_file_history":
        f = find_filepath(text)
        if f:
            args["filepath"] = f
    if tool == "list_open_issues":
        label = find_label(text)
        if label:
            args["label"] = label
    if tool == "get_pr_diff":
        pr = find_pr_number(text)
        if pr is not None:
            args["pr_number"] = pr

    missing = [name for name, p in params.items() if p.get("required") and name not in args]
    return args, missing


QUESTIONS = {
    "owner_repo": "Which repository do you mean? Write it as `owner/repo`, for example `pallets/flask`.",
    "query": "What should I search for?",
    "branch": "Which branch?",
    "base": "Which two branches or commits should I compare? For example \"between main and dev\".",
    "head": "Which two branches or commits should I compare? For example \"between main and dev\".",
    "branch_a": "Which two branches should I compare? For example \"main and dev\".",
    "branch_b": "Which two branches should I compare? For example \"main and dev\".",
    "filepath": "Which file? For example `README.md` or `src/app.py`.",
    "pr_number": "Which pull request number? For example `#42`.",
}


def question(tool: str, missing: List[str], context: Optional[Dict[str, Any]] = None) -> str:
    """Ask for the first missing argument, in plain words."""
    name = missing[0]
    if name == "repo_path":
        cloned = (context or {}).get("cloned") or []
        if cloned:
            listed = ", ".join(f"`{c}`" for c in cloned[:6])
            return (f"Which repository? Your cloned ones are {listed}. "
                    "Or name any GitHub repo as `owner/repo` and I'll clone it first.")
        return "Which repository? Name it as `owner/repo` (for example `pallets/flask`) and I'll clone it first."
    return QUESTIONS.get(name, f"What value should I use for `{name}`?")


def derivable(name: str, text: str, context: Dict[str, Any]) -> bool:
    """Could this argument have come from the text or the conversation?"""
    if name == "owner_repo":
        return bool(find_owner_repo(text) or find_loose_repo(text) or context.get("last_repo"))
    if name == "repo_path":
        return bool(find_repo_path(text, context))
    return True
