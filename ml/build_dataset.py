"""
Build the datasets for the intent model.

    python ml/build_dataset.py

Writes:
  ml/data/train.jsonl              generated training examples (prompt, tool, tier)
  ml/data/spreadsheet_cases.jsonl  the 79 cases from github_ops_mcp_test_dataset.xlsx,
                                   used only for testing (never for training)

The tier test set is evals/router_cases.jsonl (50 hand-labelled prompts).

Training examples come from three places:

  1. ml/templates.py: command-style templates, filled with slot values and
     varied (polite openings, endings, typos, lower case);
  2. ml/human_templates.py: everyday-language templates (questions, hints,
     slang), varied the way people type in chat (no capitals, "u", "pls");
  3. CLINC150 (Larson et al., EMNLP 2019; CC BY 3.0), ml/data/clinc150/:
     real crowd-written sentences. Its small talk ("hi", "who made you",
     "thanks") and its other 128 everyday intents ("book a flight", "what's the
     weather") plus its out-of-scope sentences are all labelled "chat": no
     GitHub tool is needed. A fixed sample per intent keeps the classes balanced.
     Download it with:
       curl -L -o ml/data/clinc150/data_full.json \
         https://raw.githubusercontent.com/clinc/oos-eval/master/data/data_full.json

Exact duplicates and any sentence that also appears in a test set are removed.
"""

from __future__ import annotations

import html
import json
import random
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.human_templates import HUMAN_GROUPS  # noqa: E402
from ml.templates import COMPOUND, GROUPS, PREFIXES, SLOTS, SUFFIXES, TYPOS, VERBS  # noqa: E402

DATA = ROOT / "ml" / "data"
SPREADSHEET = ROOT / "github_ops_mcp_test_dataset.xlsx"
ROUTER_CASES = ROOT / "evals" / "router_cases.jsonl"
HUMAN_CASES = ROOT / "evals" / "human_cases.jsonl"
CLINC = DATA / "clinc150" / "data_full.json"
# CLINC150 intents that are conversation with the assistant itself.
CLINC_SMALL_TALK = {
    "greeting", "goodbye", "thank_you", "are_you_a_bot", "what_can_i_ask_you", "what_is_your_name",
    "who_made_you", "how_old_are_you", "where_are_you_from", "what_are_your_hobbies", "do_you_have_pets",
    "meaning_of_life", "tell_joke", "fun_fact", "who_do_you_work_for", "yes", "no", "maybe", "repeat",
    "user_name", "change_ai_name", "change_user_name",
}
CLINC_PER_SMALL_TALK = 20   # sentences per small-talk intent
CLINC_PER_OTHER = 6         # sentences per other intent (weather, banking, travel, ...)
CLINC_OOS = 100             # out-of-scope sentences
SEED = 7
PER_TEMPLATE = 6  # filled variants per template


# ---------------------------------------------------------------- spreadsheet
def read_xlsx_rows(path: Path, sheet: int = 1):
    """Rows of one sheet as {column letter: text}, using only the standard library."""
    z = zipfile.ZipFile(path)
    shared = [
        html.unescape(re.sub(r"<[^>]+>", "", si))
        for si in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode(), re.S)
    ]
    xml = z.read(f"xl/worksheets/sheet{sheet}.xml").decode()
    rows = []
    for row in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
        cells = {}
        for col, attrs, body in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', row, re.S):
            v = re.search(r"<v>(.*?)</v>", body or "", re.S)
            t = re.search(r"<t[^>]*>(.*?)</t>", body or "", re.S)
            if 't="s"' in attrs and v:
                cells[col] = shared[int(v.group(1))]
            elif t:
                cells[col] = html.unescape(t.group(1))
            elif v:
                cells[col] = v.group(1)
        rows.append(cells)
    return rows


TOOL_NAME = re.compile(r"[a-z_]{4,}")


def parse_spreadsheet():
    """Turn the test sheet into cases with the expected tool(s) and arguments."""
    cases = []
    for r in read_xlsx_rows(SPREADSHEET):
        if not r.get("A", "").startswith("TC"):
            continue
        tool_cell = r.get("D", "").strip()
        params_text = r.get("E", "").strip()
        if tool_cell.startswith("(none)"):
            accept, steps = ["none"], []
        else:
            either = re.search(r"\bor\b", tool_cell)   # "get_repo_stats (or get_repo_info)"
            if not either:
                tool_cell = re.sub(r"\(\+[^)]*\)", "", tool_cell)  # "(+ get_contributors)" is optional
            steps = TOOL_NAME.findall(tool_cell)
            if either:                                   # either tool is fine
                accept, steps = steps, steps[:1]
            else:
                accept = steps[:1]
                if "(x2)" in tool_cell:
                    steps = steps * 2
        try:
            params = json.loads(params_text)
        except ValueError:
            params = None
        multi = bool(params) and any(k.startswith(("step", "call")) for k in params)
        cases.append({
            "id": r["A"],
            "category": r.get("B", ""),
            "prompt": r.get("C", ""),
            "accept_tools": accept,          # first tool: any of these is correct
            "steps": steps,                  # all tools the request needs, in order
            "params": None if multi else params,
            "step_params": params if multi else None,
            "placeholder": "<" in params_text,  # e.g. <your-user>: can't be checked automatically
            "expected": r.get("F", ""),
        })
    return cases


# ---------------------------------------------------------------- generation
def fill(template: str, rng: random.Random) -> str:
    repo = rng.choice(SLOTS["repo"])
    values = {
        "repo": repo,
        "repo2": rng.choice([r for r in SLOTS["repo"] if r != repo]),
        "path": repo.replace("/", "__"),
        **{k: rng.choice(v) for k, v in SLOTS.items() if k not in ("repo",)},
    }
    return template.format(**values)


def vary(text: str, rng: random.Random) -> str:
    # "can you ..." only reads naturally before a verb ("can you clone X").
    starts_with_verb = text.split()[0].lower() in VERBS
    prefix = rng.choice(PREFIXES if starts_with_verb else ["", "", "", "hey, ", "quick question: "])
    text = prefix + text + rng.choice(SUFFIXES)
    if rng.random() < 0.12:  # an occasional typo
        for right, wrong in TYPOS.items():
            if right in text:
                text = text.replace(right, wrong, 1)
                break
    if rng.random() < 0.3:
        text = text[:1].upper() + text[1:]
    return text


CASUAL = [(r"\byou\b", "u"), (r"\bplease\b", "pls"), (r"\bright now\b", "rn"), (r"\bwant to\b", "wanna"),
          (r"\bwhat's\b", "whats"), (r"\bi'm\b", "im"), (r"\bdon't\b", "dont")]


def casual(text: str, rng: random.Random) -> str:
    """Vary an everyday sentence the way people type in chat."""
    if rng.random() < 0.25:
        text = rng.choice(["", "", "hey ", "yo ", "quick q: ", "hi, ", "ok so "]) + text
    for pat, short in CASUAL:
        if rng.random() < 0.4:
            text = re.sub(pat, short, text, flags=re.I)
    if rng.random() < 0.12:
        for right, wrong in TYPOS.items():
            if right in text:
                text = text.replace(right, wrong, 1)
                break
    r = rng.random()
    if r < 0.3:
        text = text.rstrip("?.!")
    elif r < 0.4:
        text = text.rstrip("?.!") + "??"
    if rng.random() < 0.2:
        text = text[:1].upper() + text[1:]
    return text


def generate(test_prompts: set):
    rng = random.Random(SEED)
    seen, rows = set(), []
    for groups, kind in ((GROUPS, "single"), (COMPOUND, "compound"), (HUMAN_GROUPS, "human")):
        for tool, tier, templates in groups:
            for template in templates:
                for _ in range(PER_TEMPLATE * 3):
                    if sum(1 for r in rows if r["template"] == template and r["tier"] == tier) >= PER_TEMPLATE:
                        break
                    text = fill(template, rng)
                    prompt = casual(text, rng) if kind == "human" else vary(text, rng)
                    key = prompt.lower().strip(" ?.")
                    if key in seen or key in test_prompts:
                        continue
                    seen.add(key)
                    rows.append({"prompt": prompt, "tool": tool, "tier": tier,
                                 "kind": kind, "template": template})
    rows += clinc_rows(rng, seen | test_prompts)
    rng.shuffle(rows)
    return rows


def clinc_rows(rng: random.Random, skip: set):
    """A balanced sample of CLINC150's training split, all labelled "chat"."""
    if not CLINC.exists():
        print(f"note: {CLINC.relative_to(ROOT)} not found; training without CLINC150 (see the docstring)")
        return []
    data = json.loads(CLINC.read_text())
    by_intent = {}
    for text, intent in data["train"]:
        by_intent.setdefault(intent, []).append(text)
    rows = []
    for intent in sorted(by_intent):
        k = CLINC_PER_SMALL_TALK if intent in CLINC_SMALL_TALK else CLINC_PER_OTHER
        for text in rng.sample(by_intent[intent], k):
            if text.lower().strip(" ?.") not in skip:
                rows.append({"prompt": text, "tool": "chat", "tier": 1, "kind": "clinc", "template": f"clinc:{intent}"})
    for text, _ in rng.sample(data["oos_train"], CLINC_OOS):
        rows.append({"prompt": text, "tool": "chat", "tier": 1, "kind": "clinc", "template": "clinc:oos"})
    return rows


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    cases = parse_spreadsheet()
    router_cases = [json.loads(l) for l in ROUTER_CASES.read_text().splitlines() if l.strip()]
    human_cases = [json.loads(l) for l in HUMAN_CASES.read_text().splitlines() if l.strip()]
    test_prompts = {c["prompt"].lower().strip(" ?.") for c in cases + router_cases + human_cases}

    train = generate(test_prompts)
    with open(DATA / "train.jsonl", "w") as f:
        for row in train:
            f.write(json.dumps(row) + "\n")
    with open(DATA / "spreadsheet_cases.jsonl", "w") as f:
        for c in cases:
            f.write(json.dumps(c) + "\n")

    tools = sorted({r["tool"] for r in train})
    tiers = {t: sum(1 for r in train if r["tier"] == t) for t in (0, 1, 2)}
    kinds = {k: sum(1 for r in train if r["kind"] == k) for k in ("single", "compound", "human", "clinc")}
    print(f"train.jsonl: {len(train)} examples {kinds}, {len(tools)} tool classes, tiers {tiers}")
    print(f"spreadsheet_cases.jsonl: {len(cases)} cases")


if __name__ == "__main__":
    main()
