"""
Evaluate the trained intent model and the recursive harness.

    python evals/run_ml_eval.py            # print the report
    python evals/run_ml_eval.py --write    # also write docs/reports/ml_eval.md
    python evals/run_ml_eval.py --tfidf-only   # without the MiniLM half of the model

No API keys or network: GitHub and git are simulated (evals/sim_backend.py),
and the harness runs without paid models (its "free" configuration).

What is compared:

1. Tool choice on the 79 spreadsheet cases (github_ops_mcp_test_dataset.xlsx):
   keyword rules vs the trained models.
2. Tool + arguments on the spreadsheet cases whose arguments are spelled out.
3. Tier choice on the 50 router cases (evals/router_cases.jsonl).
4. End to end on the spreadsheet cases, three setups:
     A. keyword rules, single shot (the original Smart Agent)
     B. trained model, single shot (no decomposition, no repairs)
     C. trained model + recursive harness (decomposition + self-healing)
   in two workspace modes: "in order" (the sheet's intended order, one shared
   workspace, so earlier clones are there) and "fresh" (every request on an
   empty workspace, as if asked on its own).
5. Everyday language: the three trained models on evals/human_cases.jsonl and
   CLINC150's test split, plus which training data helped (from ml/results.json).
6. Estimated paid-model cost of answering the spreadsheet requests.

The chatbot's own intent model is used as deployed: TF-IDF + MiniLM when
fastembed is installed, TF-IDF alone otherwise (the report says which).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from dashboard.chatbot import harness, intent, router, slots  # noqa: E402
from dashboard.chatbot.smart_agent import BuiltInSmartAgent  # noqa: E402
from dashboard.mcp_tools.registry import TOOL_REGISTRY  # noqa: E402
from dashboard.mcp_tools.runner import mcp_manager  # noqa: E402
from run_router_eval import message_cost  # noqa: E402
from sim_backend import SimBackend  # noqa: E402

SHEET = ROOT / "ml" / "data" / "spreadsheet_cases.jsonl"
ROUTER_CASES = ROOT / "evals" / "router_cases.jsonl"
TRAIN_RESULTS = ROOT / "ml" / "results.json"
REPORT = ROOT / "docs" / "reports" / "ml_eval.md"
TIER_MODEL = {1: "claude-haiku-5-5", 2: "claude-opus-5-5"}


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


class use_backend:
    """Point the chatbot's tool runner at a simulated backend."""

    def __init__(self, sim: SimBackend):
        self.sim = sim

    def __enter__(self):
        self.saved = (mcp_manager.execute_tool, mcp_manager.get_status)
        mcp_manager.execute_tool = self.sim.execute_tool
        mcp_manager.get_status = self.sim.status
        return self.sim

    def __exit__(self, *exc):
        mcp_manager.execute_tool, mcp_manager.get_status = self.saved


# ------------------------------------------------------------------ helpers
def norm(v: Any) -> Any:
    if isinstance(v, str):
        return " ".join(w.rstrip("s") for w in v.lower().split())
    return v


def args_match(tool: str, args: Dict[str, Any], expected: Dict[str, Any]) -> bool:
    full = {k: p.get("default") for k, p in TOOL_REGISTRY[tool]["params"].items() if "default" in p}
    full.update(args)
    return all(norm(full.get(k)) == norm(v) for k, v in expected.items())


def expected_ok(case) -> bool:
    return case["expected"].lower().startswith("ok=true") or case["expected"].lower().startswith("both calls ok=true")


def checkable(case) -> bool:
    return not case["placeholder"]


# ------------------------------------------------------------------ 1-3. classification
def tool_choice(sheet) -> Dict[str, Any]:
    sim = SimBackend(cloned=["octocat__Hello-World"])
    rows = {"keyword rules": 0, "trained model": 0, "deployed (model + rule fallback)": 0}
    args_rows = {k: 0 for k in rows}
    n_args = 0
    misses = []
    with use_backend(sim):
        for c in sheet:
            kw_tool, kw_args = BuiltInSmartAgent.plan_keywords(c["prompt"])
            pred = intent.predict(c["prompt"])
            plan = BuiltInSmartAgent.plan(c["prompt"])
            deployed = plan["tool"] or plan.get("kind", "none")
            if deployed == intent.CHAT:
                deployed = "none"
            rows["keyword rules"] += kw_tool in c["accept_tools"]  # the rules never refuse
            rows["trained model"] += pred.tool in c["accept_tools"]
            rows["deployed (model + rule fallback)"] += deployed in c["accept_tools"]
            if pred.tool not in c["accept_tools"]:
                misses.append({"id": c["id"], "prompt": c["prompt"], "expected": c["accept_tools"], "predicted": pred.tool,
                               "confidence": round(pred.tool_conf, 2)})
            if c["params"] and checkable(c) and c["accept_tools"] != ["none"]:
                n_args += 1
                args_rows["keyword rules"] += kw_tool in c["accept_tools"] and args_match(kw_tool, kw_args, c["params"])
                if pred.tool in TOOL_REGISTRY:
                    margs, missing = slots.extract_args(pred.tool, c["prompt"], {"cloned": ["octocat__Hello-World"]})
                else:
                    margs, missing = {}, ["tool"]
                args_rows["trained model"] += pred.tool in c["accept_tools"] and not missing and args_match(pred.tool, margs, c["params"])
                args_rows["deployed (model + rule fallback)"] += (deployed in c["accept_tools"] and plan["tool"]
                                                                   and args_match(plan["tool"], plan["args"], c["params"]))
    return {"n": len(sheet), "tool": rows, "n_args": n_args, "args": args_rows, "misses": misses}


def tier_choice(router_cases) -> Dict[str, Any]:
    rules = sum(router.classify_rules(c["prompt"])[0] == c["expected_tier"] for c in router_cases)
    model = sum(intent.predict(c["prompt"]).tier == c["expected_tier"] for c in router_cases)
    live = sum(router.classify(c["prompt"])[0] == c["expected_tier"] for c in router_cases)
    return {"n": len(router_cases), "keyword rules": rules, "trained model": model,
            "deployed (model + long-prompt rule)": live}


# ------------------------------------------------------------------ 4. end to end
def run_single_shot(prompt: str, sim: SimBackend, trained: bool) -> List[tuple]:
    """Setups A and B: split on 'and then', one tool per step, no repairs."""
    with use_backend(sim):
        for step in router.split_steps(prompt):
            if trained:
                plan = BuiltInSmartAgent.plan(step)
                tool, args = plan["tool"], plan["args"]
            else:
                tool, args = BuiltInSmartAgent.plan_keywords(step)
            if tool:
                sim.execute_tool(tool, args)
    return sim.calls


def run_harness(prompt: str, sim: SimBackend) -> Dict[str, Any]:
    with use_backend(sim):
        return asyncio.run(harness.run(prompt, {}, execute=sim.execute_tool, use_models=False))


def judge(case, calls: List[tuple], sim_results: List[Dict[str, Any]], asked: bool = False) -> bool:
    """Did the request get the right tool calls and the expected outcome?

    Cases with a <placeholder> ("use any empty repo you own") can't be answered
    without the user's own value, so asking for it also counts as right.
    """
    if asked and case["placeholder"]:
        return True
    names = [t for t, _ in calls]
    if case["accept_tools"] == ["none"]:
        return not calls
    if not any(t in case["accept_tools"] for t in names):
        return False
    needed = list(case["steps"])
    for t in needed:                      # every required tool, as many times as required
        if names.count(t) < needed.count(t):
            return False
    if not checkable(case):
        return True
    if case["params"]:
        tool_calls = [(t, a, r) for (t, a), r in zip(calls, sim_results) if t in case["accept_tools"]]
        if not any(args_match(t, a, case["params"]) for t, a, _ in tool_calls):
            return False
        if not case["expected"].lower().startswith("ok="):  # e.g. "One call to get_repo_stats or ..."
            return bool(tool_calls[-1][2]["ok"])
        last = tool_calls[-1][2]
        return bool(last["ok"]) == expected_ok(case)
    if case["step_params"]:
        for expected_args in case["step_params"].values():
            if not any(t in TOOL_REGISTRY and args_match(t, a, expected_args) for t, a in calls):
                return False
    # The final call of each needed tool must succeed (earlier ones may have been repaired).
    last = {}
    for (t, _), r in zip(calls, sim_results):
        last[t] = r
    return all(last[t]["ok"] for t in set(needed))


class recording(SimBackend):
    def __init__(self, cloned=()):
        super().__init__(cloned)
        self.results: List[Dict[str, Any]] = []

    def execute_tool(self, tool, args):
        r = super().execute_tool(tool, args)
        self.results.append(r)
        return r


def end_to_end(sheet) -> Dict[str, Any]:
    setups = ["A. keyword rules, single shot", "B. trained model, single shot", "C. trained model + recursive harness"]
    out = {}
    for mode in ("in order", "fresh"):
        shared = {s: recording() for s in setups}
        scores = {s: 0 for s in setups}
        per_case = []
        repairs = tool_calls = 0
        for c in sheet:
            row = {"id": c["id"]}
            for s in setups:
                sim = shared[s] if mode == "in order" else recording()
                before = len(sim.calls)
                if s.startswith("C"):
                    res = run_harness(c["prompt"], sim)
                    asked = any(st["how"] == "ask" for st in res["harness"]["steps"])
                    repairs += res["harness"]["repairs"]
                else:
                    run_single_shot(c["prompt"], sim, trained=s.startswith("B"))
                    asked = False
                calls, results = sim.calls[before:], sim.results[before:]
                ok = judge(c, calls, results, asked)
                scores[s] += ok
                row[s] = ok
                if s.startswith("C"):
                    tool_calls += len(calls)
            per_case.append(row)
        out[mode] = {"scores": scores, "cases": per_case, "harness_repairs": repairs, "harness_tool_calls": tool_calls}
    return {"n": len(sheet), "setups": setups, "modes": out}


# ------------------------------------------------------------------ 5. cost
def cost_estimate(sheet) -> Dict[str, Any]:
    """Paid-model calls needed for the spreadsheet requests, with all keys saved.

    - Always Opus / always Haiku: every request goes to that model, which calls
      the tools itself: one model call per tool round plus one to answer.
    - Router without harness: Tier 0 is free; others go to their tier's model
      as above.
    - Router + harness: steps the trained model handles run locally; one model
      call writes the answer when the request needs reasoning (as harness.run
      decides).
    """
    totals = {"Always Opus": [0, 0.0], "Always Haiku": [0, 0.0], "Router, no harness": [0, 0.0],
              "Router + recursive harness": [0, 0.0]}
    for c in sheet:
        rounds = max(1, len(c["steps"])) + 1 if c["accept_tools"] != ["none"] else 1
        tier, _ = router.classify(c["prompt"])
        for name, model in (("Always Opus", "claude-opus-5-5"), ("Always Haiku", "claude-haiku-5-5")):
            totals[name][0] += rounds
            totals[name][1] += rounds * message_cost(model) / 2  # message_cost covers two calls
        if tier > 0:
            totals["Router, no harness"][0] += rounds
            totals["Router, no harness"][1] += rounds * message_cost(TIER_MODEL[tier]) / 2
        steps = harness.decompose(c["prompt"])
        uses_harness = harness.should_use(c["prompt"], tier)
        if not uses_harness and tier > 0:
            calls = rounds
        else:
            calls = 1 if (tier >= 1 and (len(steps) > 1 or tier == 2)) else 0
        totals["Router + recursive harness"][0] += calls
        totals["Router + recursive harness"][1] += calls * message_cost(TIER_MODEL[max(tier, 1)]) / 2
    return {k: {"calls": v[0], "usd": round(v[1], 4)} for k, v in totals.items()}


# ------------------------------------------------------------------ report
def evaluate() -> Dict[str, Any]:
    sheet = load_jsonl(SHEET)
    router_cases = load_jsonl(ROUTER_CASES)
    trained = json.loads(TRAIN_RESULTS.read_text()) if TRAIN_RESULTS.exists() else {}
    return {"tool": tool_choice(sheet), "tier": tier_choice(router_cases), "e2e": end_to_end(sheet),
            "cost": cost_estimate(sheet), "training": trained, "model_meta": intent.get_model().meta,
            "intent_source": intent.predict("hello").source}


def pct(a: int, n: int) -> str:
    return f"{a}/{n} ({a / n:.0%})"


def render(res: Dict[str, Any]) -> str:
    t, r, e, cost, tr = res["tool"], res["tier"], res["e2e"], res["cost"], res["training"]
    models = {m["model"]: m for m in tr.get("models", [])}
    minilm = models.get("minilm_logreg")
    tfidf = models.get("tfidf_logreg", {})
    mixed = models.get("tfidf+minilm")
    src = res["intent_source"]
    running = ("TF-IDF + MiniLM (model C)" if src == "tfidf+minilm" else "TF-IDF alone (model A; fastembed not installed)")
    sources = tr.get("train_sources", {})
    L = [
        "# Trained intent model and recursive harness: evaluation",
        "",
        "Generated by `evals/run_ml_eval.py`. No API keys or network: GitHub and git are simulated "
        "(`evals/sim_backend.py`), and the harness runs without paid models.",
        "",
        f"Intent model used in sections 1-4: **{running}**.",
        "",
        "## Data",
        "",
        f"- **Training:** {tr.get('train_examples', '?')} examples, "
        f"{tr.get('tool_classes', '?')} tool classes (25 tools, `none` for unsupported requests, `chat` for "
        "conversation and anything that isn't a GitHub request) and 3 tiers (`ml/data/train.jsonl`, built by "
        "`ml/build_dataset.py`). They come from three sources:",
        f"  - {sources.get('single', 0) + sources.get('compound', 0)} command-style sentences from templates "
        "(`ml/templates.py`), e.g. \"list branches of X\";",
        f"  - {sources.get('human', 0)} everyday-language sentences from templates (`ml/human_templates.py`): "
        "questions, hints, slang and abbreviations, e.g. \"is X still alive?\", \"grab X for me\";",
        f"  - {sources.get('clinc', 0)} real sentences written by people, sampled from the public CLINC150 "
        "dataset (Larson et al., *An Evaluation Dataset for Intent Classification and Out-of-Scope "
        "Prediction*, EMNLP 2019; CC BY 3.0): its small talk and its 128 non-GitHub intents (weather, "
        "banking, travel, ...) plus out-of-scope sentences, all labelled `chat`.",
        f"- **Tool test set:** the {t['n']} cases of `github_ops_mcp_test_dataset.xlsx` "
        "(`ml/data/spreadsheet_cases.jsonl`). Never used for training.",
        f"- **Tier test set:** the {r['n']} hand-labelled prompts of `evals/router_cases.jsonl`. Never used for training.",
        f"- **Everyday-language test set:** {tr.get('test_sets', {}).get('human', '?')}, `evals/human_cases.jsonl`, "
        "written before the everyday training sentences and with different repositories.",
        f"- **CLINC150 test split:** {tr.get('test_sets', {}).get('clinc', '?')} that are not GitHub requests; "
        "the training set only uses CLINC150's training split.",
        "- Repository names, queries and branch names in the test sets don't appear in the training data, "
        "and no test sentence appears in it.",
        "",
        "## 1. Choosing the tool",
        "",
        "| Method | Correct tool (spreadsheet) |",
        "| --- | --- |",
    ]
    for name, v in t["tool"].items():
        L.append(f"| {name} | {pct(v, t['n'])} |")
    for name, label in (("tfidf_logreg", "A. TF-IDF + logistic regression"),
                        ("minilm_logreg", "B. MiniLM embeddings + logistic regression"),
                        ("tfidf+minilm", "C. A and B combined")):
        if name in models:
            L.append(f"| {label} (from ml/train.py) | {models[name]['tool_correct']} ({models[name]['tool_accuracy']:.0%}) |")
    L += [
        "",
        "\"trained model\" and \"deployed\" rows use the intent model named at the top. "
        "Cross-validation on the training set, holding out whole templates (sentence patterns the model "
        "never saw): "
        f"TF-IDF {tfidf.get('tool_head', {}).get('cv_accuracy', 0):.0%}"
        + (f", MiniLM {minilm['tool_head']['cv_accuracy']:.0%}" if minilm else "") + ". "
        "This is much lower than the test score because a held-out template is a phrasing "
        "with no close relative in training.",
        "",
        "**Tool and arguments both right** (spreadsheet cases whose arguments are written out, "
        f"{t['n_args']} cases):",
        "",
        "| Method | Tool + arguments correct |",
        "| --- | --- |",
    ]
    for name, v in t["args"].items():
        L.append(f"| {name} | {pct(int(v), t['n_args'])} |")
    L += ["", "Trained model's wrong tools:", "", "| Case | Prompt | Expected | Predicted (confidence) |",
          "| --- | --- | --- | --- |"]
    for m in t["misses"]:
        L.append(f"| {m['id']} | {m['prompt'][:80].replace('|', '/')} | {', '.join(m['expected'])} | "
                 f"{m['predicted']} ({m['confidence']}) |")
    L += [
        "",
        "## 2. Choosing the tier",
        "",
        "| Method | Correct tier (router cases) |",
        "| --- | --- |",
    ]
    for name, v in r.items():
        if name != "n":
            L.append(f"| {name} | {pct(v, r['n'])} |")
    for name, label in (("tfidf_logreg", "A. TF-IDF"), ("minilm_logreg", "B. MiniLM"), ("tfidf+minilm", "C. A and B combined")):
        if name in models:
            L.append(f"| {label} (from ml/train.py) | {models[name]['tier_correct']} ({models[name]['tier_accuracy']:.0%}) |")
    L += [
        "",
        "## 3. End to end",
        "",
        "Success means: the right tools were called (all of them, for multi-step requests), with the "
        "spreadsheet's arguments where they are spelled out, and the result was the expected success or "
        "error. Unsupported requests (push, delete, ...) succeed only if no tool was called. "
        "For the cases that need the user's own value (\"use any empty repo you own\"), asking for it "
        "also counts (only the harness asks).",
        "",
        "| Setup | In order (shared workspace) | Fresh workspace per request |",
        "| --- | --- | --- |",
    ]
    for s in e["setups"]:
        L.append(f"| {s} | {pct(e['modes']['in order']['scores'][s], e['n'])} | {pct(e['modes']['fresh']['scores'][s], e['n'])} |")
    fresh = e["modes"]["fresh"]
    L += [
        "",
        f"In the fresh-workspace run the harness made {fresh['harness_repairs']} repairs "
        "(mostly cloning a repository that a request needed but that wasn't cloned yet).",
        "",
        "Cases where the setups disagree (fresh workspace):",
        "",
        "| Case | A | B | C |",
        "| --- | --- | --- | --- |",
    ]
    for row in fresh["cases"]:
        vals = [row[s] for s in e["setups"]]
        if len(set(vals)) > 1:
            L.append(f"| {row['id']} | " + " | ".join("yes" if v else "no" for v in vals) + " |")
    L += [
        "",
        "## 4. Everyday language",
        "",
        "How well each model understands the way people actually type. *Everyday* is tool accuracy on "
        "the everyday-language test set. *No tool on CLINC150* is the share of the 5,500 non-GitHub test "
        "sentences (\"what's my credit score\", \"tell me a joke\") for which the model correctly picks no "
        "GitHub tool.",
        "",
        "| Model | Everyday | No tool on CLINC150 | Spreadsheet | Tier |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, label in (("tfidf_logreg", "A. TF-IDF"), ("minilm_logreg", "B. MiniLM"), ("tfidf+minilm", "C. A and B combined")):
        m = models.get(name)
        if m:
            L.append(f"| {label} | {m['human_correct']} ({m['human_accuracy']:.0%}) | "
                     f"{m.get('clinc_no_tool_rate', 0):.1%} | {m['tool_accuracy']:.0%} | {m['tier_accuracy']:.0%} |")
    if mixed:
        L += ["", f"Model C gives TF-IDF a weight of {mixed['tool_mix']['weight_tfidf']:.1f} for the tool and "
              f"{mixed['tier_mix']['weight_tfidf']:.1f} for the tier; both weights were picked on out-of-fold "
              "predictions of the training set, not on these test sets."]
    if tr.get("ablation"):
        L += ["", "**What each training source adds** (model A retrained on part of the data):", "",
              "| Training data | Examples | Everyday | No tool on CLINC150 | Spreadsheet |", "| --- | --- | --- | --- | --- |"]
        for a in tr["ablation"]:
            L.append(f"| {a['data']} | {a['examples']} | {a['human_accuracy']:.0%} | "
                     f"{a.get('clinc_no_tool_rate', 0):.1%} | {a['tool_accuracy']:.0%} |")
        L += ["", "The everyday sentences teach the GitHub requests in plain words; CLINC150 teaches what is "
              "*not* a GitHub request. On its own, CLINC150 makes the model too quick to answer `chat` "
              "(everyday accuracy drops); both together give the best balance."]
    L += [
        "",
        "When the model is still unsure (below a confidence bar picked in training: the level that 90% of "
        "correct out-of-fold predictions reach), the chatbot doesn't guess: it uses a paid model if one is "
        "available, and otherwise offers its two or three likeliest readings as numbered options.",
        "",
        "## 5. Estimated paid-model cost",
        "",
        "Model calls needed to answer the spreadsheet requests with every key saved, at "
        "3,000 input + 500 output tokens per call (Tier 1 = Claude Haiku 5.5, Tier 2 = Claude Opus 5.5). "
        "An estimate: real token counts vary.",
        "",
        "| Strategy | Model calls | Estimated cost |",
        "| --- | --- | --- |",
    ]
    for name, v in cost.items():
        L.append(f"| {name} | {v['calls']} | ${v['usd']:.4f} |")
    L += [
        "",
        "## Which model is deployed and why",
        "",
        "Model C (TF-IDF + MiniLM) when fastembed is installed (`pip install -e \".[ml]\"`), otherwise "
        "model A. C understands everyday language best (section 4): sentence embeddings capture meaning, "
        "so \"is X still alive?\" lands near \"commit activity of X\" without sharing words. A keeps the "
        "exact-wording strengths (it is best on the command-style spreadsheet) and is the fallback: it runs "
        "in plain Python in well under a millisecond. The MiniLM model (86 MB) loads in the background when "
        "the dashboard starts, so the first messages may be answered by A alone. With C, a message takes "
        "about 2 ms.",
        "",
        "## Limits",
        "",
        "- Apart from CLINC150, the training sentences are generated from templates written by the project "
        "author, who also wrote the test sets (the everyday test set first). Names and sentences were kept "
        "apart, but the style is similar, so real users will likely score lower than these numbers.",
        "- The CLINC150 test sentences come from the same collection as the CLINC150 training sentences, so "
        "the no-tool rate is an in-distribution measurement.",
        "- The test sets are small (79, 50 and 122 cases): one case is 1.3, 2 and 0.8 percentage points.",
        "- End-to-end results use a simulated backend; real GitHub data and real git errors may differ.",
        "- The trained models were never tuned on these test sets. The harness's splitting rules and the "
        "argument rules were, however, debugged using failures seen on the spreadsheet (for example, not "
        "splitting inside quoted text), so section 3 is not a fully independent measurement.",
        "- The harness was evaluated without paid models. With keys, low-confidence steps and the final "
        "answer go to a model, which these numbers don't measure.",
        "- Arguments are read by rules (`dashboard/chatbot/slots.py`), not learned.",
        "",
    ]
    return "\n".join(L)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--tfidf-only", action="store_true", help="don't load the MiniLM half of the intent model")
    args = parser.parse_args()
    if not args.tfidf_only:
        intent.start_embeddings(block=True)
    res = evaluate()
    report = render(res)
    print(report)
    if args.write:
        REPORT.write_text(report)
        print(f"Wrote {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
