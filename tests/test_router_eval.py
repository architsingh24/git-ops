"""Guards the router's measured quality (see evals/run_router_eval.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

import run_router_eval  # noqa: E402


def test_router_accuracy_does_not_regress():
    res = run_router_eval.evaluate()
    assert res["n"] >= 50
    # Baseline measured on 2026-12-03: 43/50 correct, 4 under-routed.
    assert res["correct"] >= 43, [r["prompt"] for r in res["under"] + res["over"]]
    assert len(res["under"]) <= 4


def test_router_is_cheaper_than_always_frontier():
    cost = run_router_eval.evaluate()["cost"]
    assert cost["router"] < 0.5 * cost["always_opus"]
