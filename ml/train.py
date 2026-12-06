"""
Train and compare the intent models.

    pip install -e ".[ml]"
    python ml/build_dataset.py
    python ml/train.py

Three models are trained to predict, from a message, the tool it needs
(25 tools + "none") and the tier it needs (0, 1, 2):

  A. TF-IDF + logistic regression: words, word pairs and letter triples
     (dashboard/chatbot/intent.py:features), weighted by TF-IDF.
  B. MiniLM + logistic regression: each message becomes a 384-number sentence
     embedding (sentence-transformers/all-MiniLM-L6-v2, via fastembed).
  C. A and B together: a weighted average of their probabilities. The weight
     is picked on out-of-fold predictions of the training set.

The training set mixes command-style sentences, everyday-language sentences
and real sentences from CLINC150 (see ml/build_dataset.py).

The regularisation strength C and the class weighting are picked by 5-fold
cross-validation on the training set (balanced accuracy), grouped by template so that sentences made from the same
template never sit on both sides of a split. The models are then tested on
data they never saw:

  * tool accuracy on the 79 spreadsheet cases (ml/data/spreadsheet_cases.jsonl);
  * tier accuracy on the 50 router cases (evals/router_cases.jsonl);
  * tool accuracy on 122 everyday-language messages (evals/human_cases.jsonl);
  * on CLINC150's own test split (5,500 sentences, never trained on): how
    often a non-GitHub sentence wrongly triggers a GitHub tool.

An ablation then retrains model A on parts of the data to show what each
source adds.

Model A is exported to dashboard/chatbot/trained/intent_model.json and model
B's classifiers plus C's weights to trained/intent_embed.json. The chatbot
runs C when fastembed is installed and A alone otherwise. Results go to
ml/results.json.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dashboard.chatbot.intent import (EMBED_CACHE, EMBED_MODEL, EMBED_PATH, MODEL_PATH,  # noqa: E402
                                      IntentModel, features, normalize)

DATA = ROOT / "ml" / "data"
RESULTS = ROOT / "ml" / "results.json"
C_GRID = [0.5, 1, 2, 5, 10, 20, 50, 100, 200]
WEIGHTS = [None, "balanced"]  # "balanced" gives rarer classes (e.g. Tier 2) more weight


def load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


NO_TOOL_CLASSES = {"chat", "none"}


def load_clinc_test():
    """CLINC150 test sentences (in-scope and out-of-scope); empty if not downloaded."""
    path = DATA / "clinc150" / "data_full.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    return [t for t, _ in data["test"]] + [t for t, _ in data["oos_test"]]


def tool_correct(pred: str, case) -> bool:
    return pred in case["accept_tools"]


# ------------------------------------------------------------ feature makers
def tfidf_vectorizer():
    return TfidfVectorizer(analyzer=features, sublinear_tf=True, min_df=2)


class MiniLM:
    def __init__(self):
        from fastembed import TextEmbedding  # only needed for model B
        self.model = TextEmbedding(EMBED_MODEL, cache_dir=str(EMBED_CACHE))
        self.cache = {}

    def encode(self, texts):
        # The embedding sees the normalised text too, so both models get the same input.
        todo = [t for t in dict.fromkeys(texts) if t not in self.cache]
        if todo:
            self.cache.update(zip(todo, self.model.embed([normalize(t) for t in todo])))
        return np.array([self.cache[t] for t in texts])


# ------------------------------------------------------------ training
def pick_params(X, y, groups):
    """C and class weighting with the best grouped 5-fold balanced accuracy.

    Balanced accuracy (the mean of per-class recall) is used because the
    classes have very different sizes; plain accuracy would favour ignoring
    the small ones.
    """
    best = None
    for weight in WEIGHTS:
        for c in C_GRID:
            scores, accs = [], []
            for tr, va in GroupKFold(n_splits=5).split(X, y, groups):
                clf = LogisticRegression(C=c, class_weight=weight, max_iter=3000)
                clf.fit(X[tr], y[tr])
                pred = clf.predict(X[va])
                scores.append(balanced_accuracy_score(y[va], pred))
                accs.append((pred == y[va]).mean())
            score = float(np.mean(scores))
            if best is None or score > best["cv_balanced_accuracy"]:
                best = {"C": c, "class_weight": weight, "cv_balanced_accuracy": round(score, 4),
                        "cv_accuracy": round(float(np.mean(accs)), 4)}
    return best


def fit_head(X, y, groups):
    params = pick_params(X, y, groups)
    clf = LogisticRegression(C=params["C"], class_weight=params["class_weight"], max_iter=3000).fit(X, y)
    return clf, params


def tool_scores(encode, tool_clf, sheet, human, clinc):
    """Tool accuracy on the spreadsheet and everyday messages; CLINC no-tool rate."""
    sheet_ok = [tool_correct(p, c) for p, c in zip(tool_clf.predict(encode([c["prompt"] for c in sheet])), sheet)]
    human_pred = tool_clf.predict(encode([c["prompt"] for c in human]))
    human_ok = [tool_correct(p, c) for p, c in zip(human_pred, human)]
    out = {
        "tool_accuracy": round(sum(sheet_ok) / len(sheet), 4),
        "tool_correct": f"{sum(sheet_ok)}/{len(sheet)}",
        "human_accuracy": round(sum(human_ok) / len(human), 4),
        "human_correct": f"{sum(human_ok)}/{len(human)}",
        "human_errors": [{"id": c["id"], "prompt": c["prompt"], "expected": c["accept_tools"], "predicted": str(p)}
                         for p, c, ok in zip(human_pred, human, human_ok) if not ok],
    }
    if clinc:
        no_tool = sum(p in NO_TOOL_CLASSES for p in tool_clf.predict(encode(clinc)))
        out["clinc_no_tool_rate"] = round(no_tool / len(clinc), 4)
        out["clinc_no_tool"] = f"{no_tool}/{len(clinc)}"
    return out


def evaluate(name, encode, tool_clf, tier_clf, sheet, router, human, clinc):
    t0 = time.perf_counter()
    tool_pred = tool_clf.predict(encode([c["prompt"] for c in sheet]))
    tier_pred = tier_clf.predict(encode([c["prompt"] for c in router]))
    ms = (time.perf_counter() - t0) * 1000 / (len(sheet) + len(router))
    tool_ok = [tool_correct(p, c) for p, c in zip(tool_pred, sheet)]
    tier_ok = [int(p) == c["expected_tier"] for p, c in zip(tier_pred, router)]
    return {
        "model": name,
        **tool_scores(encode, tool_clf, sheet, human, clinc),
        "tier_accuracy": round(sum(tier_ok) / len(router), 4),
        "tier_correct": f"{sum(tier_ok)}/{len(router)}",
        "ms_per_message": round(ms, 2),
        "tool_errors": [
            {"id": c["id"], "prompt": c["prompt"], "expected": c["accept_tools"], "predicted": p}
            for p, c, ok in zip(tool_pred, sheet, tool_ok) if not ok
        ],
        "tier_errors": [
            {"prompt": c["prompt"], "expected": c["expected_tier"], "predicted": int(p)}
            for p, c, ok in zip(tier_pred, router, tier_ok) if not ok
        ],
    }


def oof_probs(X, y, groups, params):
    """Out-of-fold class probabilities (grouped 5-fold), columns in sorted class order."""
    classes = np.unique(y)
    P = np.zeros((len(y), len(classes)))
    for tr, va in GroupKFold(n_splits=5).split(X, y, groups):
        clf = LogisticRegression(C=params["C"], class_weight=params["class_weight"], max_iter=3000).fit(X[tr], y[tr])
        P[np.ix_(va, np.searchsorted(classes, clf.classes_))] = clf.predict_proba(X[va])
    return P, classes


KEEP_CORRECT = 0.90  # the confidence bar keeps this share of right answers


def pick_threshold(P, classes, y):
    """The confidence below which the chatbot treats a prediction as unsure.

    Chosen on out-of-fold predictions: the level that 90% of the *correct*
    predictions reach. Below it, the chatbot asks or uses a paid model.
    """
    conf, pred = P.max(1), classes[P.argmax(1)]
    right = pred == y
    bar = float(np.quantile(conf[right], 1 - KEEP_CORRECT))
    return {"min_confidence": round(bar, 3),
            "wrong_below_bar": round(float((conf[~right] < bar).mean()), 3) if (~right).any() else None}


def mix_weight(Pa, Pb, classes, y):
    """The share of model A (0..1) that gives the best out-of-fold balanced accuracy."""
    best = None
    for w in np.round(np.arange(0, 1.01, 0.1), 1):
        pred = classes[(w * Pa + (1 - w) * Pb).argmax(1)]
        score = balanced_accuracy_score(y, pred)
        if best is None or score > best["cv_balanced_accuracy"]:
            best = {"weight_tfidf": float(w), "cv_balanced_accuracy": round(float(score), 4),
                    "cv_accuracy": round(float((pred == y).mean()), 4)}
    w = best["weight_tfidf"]
    best.update(pick_threshold(w * Pa + (1 - w) * Pb, classes, y))
    return best


class Mixed:
    """Model C: a weighted average of model A's and model B's probabilities."""

    def __init__(self, vec, clf_a, enc, clf_b, weight_a):
        assert list(clf_a.classes_) == list(clf_b.classes_)
        self.vec, self.a, self.enc, self.b, self.w = vec, clf_a, enc, clf_b, weight_a
        self.classes_ = clf_a.classes_

    def predict_proba(self, texts):
        return (self.w * self.a.predict_proba(self.vec.transform(texts))
                + (1 - self.w) * self.b.predict_proba(self.enc.encode(texts)))

    def predict(self, texts):
        return self.classes_[self.predict_proba(texts).argmax(1)]


# ------------------------------------------------------------ export
def export_tfidf(vec, tool_clf, tier_clf, meta):
    """Save model A as JSON for the pure-Python runtime in intent.py."""
    def head(clf):
        rows = []
        for row in clf.coef_:
            rows.append({str(j): round(float(w), 5) for j, w in enumerate(row) if abs(w) >= 1e-3})
        if len(clf.classes_) == 2:  # binary LR stores one row; not expected here
            raise ValueError("expected a multi-class head")
        return {"classes": [str(c) for c in clf.classes_],
                "coef": rows, "intercept": [round(float(b), 5) for b in clf.intercept_]}

    data = {
        "meta": meta,
        "sublinear_tf": True,
        "vocab": {k: int(v) for k, v in vec.vocabulary_.items()},
        "idf": [round(float(x), 6) for x in vec.idf_],
        "heads": {"tool": head(tool_clf), "tier": head(tier_clf)},
    }
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_PATH.write_text(json.dumps(data, separators=(",", ":")))
    return data


def export_embedding_heads(tool_b, tier_b, mix_tool, mix_tier, meta):
    """Save model B's classifiers, the mixing weights and model C's confidence bars."""
    def head(clf):
        return {"classes": [str(c) for c in clf.classes_],
                "coef": [[round(float(w), 5) for w in row] for row in clf.coef_],
                "intercept": [round(float(b), 5) for b in clf.intercept_]}
    EMBED_PATH.write_text(json.dumps({
        "model": EMBED_MODEL, "meta": meta,
        "weight_tfidf": {"tool": mix_tool["weight_tfidf"], "tier": mix_tier["weight_tfidf"]},
        "min_confidence": {"tool": mix_tool["min_confidence"], "tier": mix_tier["min_confidence"]},
        "heads": {"tool": head(tool_b), "tier": head(tier_b)},
    }, separators=(",", ":")))


def main():
    train = load_jsonl(DATA / "train.jsonl")
    sheet = load_jsonl(DATA / "spreadsheet_cases.jsonl")
    router = load_jsonl(ROOT / "evals" / "router_cases.jsonl")
    human = load_jsonl(ROOT / "evals" / "human_cases.jsonl")
    clinc = load_clinc_test()
    texts = [r["prompt"] for r in train]
    y_tool = np.array([r["tool"] for r in train])
    y_tier = np.array([str(r["tier"]) for r in train])
    groups = np.array([r["template"] for r in train])
    results = {"train_examples": len(train), "tool_classes": len(set(y_tool)),
               "train_sources": {k: int(sum(r["kind"] == k for r in train)) for k in ("single", "compound", "human", "clinc")},
               "test_sets": {"tool": f"spreadsheet ({len(sheet)} cases)", "tier": f"router_cases ({len(router)} cases)",
                             "human": f"human_cases ({len(human)} cases)", "clinc": f"CLINC150 test ({len(clinc)} sentences)"},
               "models": []}

    # The tier head skips the CLINC150 rows: they are all "chat" with a filler
    # tier, and 1,300 of them would drown the 144 Tier 2 examples.
    tier_rows = np.array([r["kind"] != "clinc" for r in train])

    # --- Model A: TF-IDF + logistic regression
    vec = tfidf_vectorizer()
    X = vec.fit_transform(texts)
    tool_a, info_tool_a = fit_head(X, y_tool, groups)
    tier_a, info_tier_a = fit_head(X[tier_rows], y_tier[tier_rows], groups[tier_rows])
    oof_tool_a, tool_classes = oof_probs(X, y_tool, groups, info_tool_a)
    oof_tier_a, tier_classes = oof_probs(X[tier_rows], y_tier[tier_rows], groups[tier_rows], info_tier_a)
    info_tool_a.update(pick_threshold(oof_tool_a, tool_classes, y_tool))
    info_tier_a.update(pick_threshold(oof_tier_a, tier_classes, y_tier[tier_rows]))
    res_a = evaluate("tfidf_logreg", lambda t: vec.transform(t), tool_a, tier_a, sheet, router, human, clinc)
    res_a.update({"features": X.shape[1], "tool_head": info_tool_a, "tier_head": info_tier_a})
    results["models"].append(res_a)

    meta = {"trained_on": len(train), "features": X.shape[1], "tool_head": info_tool_a,
            "tier_head": info_tier_a, "tool_accuracy_spreadsheet": res_a["tool_accuracy"],
            "tier_accuracy_router_cases": res_a["tier_accuracy"], "tool_accuracy_human": res_a["human_accuracy"]}
    export_tfidf(vec, tool_a, tier_a, meta)

    # The exported JSON model must give the same answers as scikit-learn.
    runtime = IntentModel.load()
    probe = [c["prompt"] for c in sheet] + [c["prompt"] for c in router]
    same = sum(runtime.predict(p).tool == t for p, t in zip(probe, tool_a.predict(vec.transform(probe))))
    results["export_agreement"] = f"{same}/{len(probe)}"

    # --- Model B: MiniLM embeddings + logistic regression
    try:
        enc = MiniLM()
    except ImportError:
        print("fastembed not installed; skipping models B and C (pip install -e '.[ml]')")
        enc = None
    if enc:
        E = enc.encode(texts)
        tool_b, info_tool_b = fit_head(E, y_tool, groups)
        tier_b, info_tier_b = fit_head(E[tier_rows], y_tier[tier_rows], groups[tier_rows])
        res_b = evaluate("minilm_logreg", enc.encode, tool_b, tier_b, sheet, router, human, clinc)
        res_b.update({"features": E.shape[1], "tool_head": info_tool_b, "tier_head": info_tier_b})
        results["models"].append(res_b)

        # --- Model C: A and B together. The share given to A is picked on
        # out-of-fold predictions of the training set, never on a test set.
        w_tool = mix_weight(oof_tool_a, oof_probs(E, y_tool, groups, info_tool_b)[0], tool_classes, y_tool)
        w_tier = mix_weight(oof_tier_a, oof_probs(E[tier_rows], y_tier[tier_rows], groups[tier_rows], info_tier_b)[0],
                            tier_classes, y_tier[tier_rows])
        tool_c = Mixed(vec, tool_a, enc, tool_b, w_tool["weight_tfidf"])
        tier_c = Mixed(vec, tier_a, enc, tier_b, w_tier["weight_tfidf"])
        res_c = evaluate("tfidf+minilm", list, tool_c, tier_c, sheet, router, human, clinc)
        res_c.update({"tool_mix": w_tool, "tier_mix": w_tier,
                      "tool_head": {"cv_accuracy": w_tool["cv_accuracy"]},
                      "tier_head": {"cv_accuracy": w_tier["cv_accuracy"]}})
        results["models"].append(res_c)
        export_embedding_heads(tool_b, tier_b, w_tool, w_tier,
                               {"tool_accuracy_spreadsheet": res_c["tool_accuracy"],
                                "tool_accuracy_human": res_c["human_accuracy"],
                                "tier_accuracy_router_cases": res_c["tier_accuracy"]})

    # --- Ablation: what each data source adds (model A, tool head only)
    results["ablation"] = []
    kinds = np.array([r["kind"] for r in train])
    for label, keep in [("commands only", {"single", "compound"}),
                        ("+ everyday sentences", {"single", "compound", "human"}),
                        ("+ CLINC150", {"single", "compound", "clinc"}),
                        ("all", {"single", "compound", "human", "clinc"})]:
        idx = np.array([k in keep for k in kinds])
        v = tfidf_vectorizer()
        Xs = v.fit_transform([t for t, m in zip(texts, idx) if m])
        clf, info = fit_head(Xs, y_tool[idx], groups[idx])
        row = {"data": label, "examples": int(idx.sum()), **tool_scores(v.transform, clf, sheet, human, clinc)}
        row.pop("human_errors")
        results["ablation"].append(row)

    RESULTS.write_text(json.dumps(results, indent=2) + "\n")
    for m in results["models"]:
        print(f"{m['model']:15s} tool {m['tool_correct']} ({m['tool_accuracy']:.1%})  "
              f"tier {m['tier_correct']} ({m['tier_accuracy']:.1%})  "
              f"everyday {m['human_correct']} ({m['human_accuracy']:.1%})  "
              f"CLINC no-tool {m.get('clinc_no_tool_rate', 0):.1%}  "
              f"cv tool {m['tool_head']['cv_accuracy']:.1%} tier {m['tier_head']['cv_accuracy']:.1%}  "
              f"{m['ms_per_message']} ms/msg")
    for a in results["ablation"]:
        print(f"  {a['data']:22s} n={a['examples']:5d}  sheet {a['tool_accuracy']:.1%}  "
              f"everyday {a['human_accuracy']:.1%}  CLINC no-tool {a.get('clinc_no_tool_rate', 0):.1%}")
    print("export agreement:", results["export_agreement"], "| model size:",
          f"{MODEL_PATH.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
