"""
Trained intent model: which tool does a message need, and which tier?

The model is trained by `ml/train.py` on the dataset built by
`ml/build_dataset.py` and saved as plain JSON (`trained/intent_model.json`):
a vocabulary, IDF weights and two linear classifiers (logistic regression).
Running it needs only the Python standard library, so the dashboard doesn't
depend on scikit-learn.

    predict("show the last 3 commits of acme__demo")
    -> Prediction(tool="list_commits", tool_conf=0.93, tier=0, tier_conf=0.88, ...)

Text goes through `normalize()` first, which replaces repository names, folder
names and numbers with placeholders (REPO, PATH, NUM). The model then learns
the *wording* of a request rather than memorising repository names.

Everyday language: when fastembed is installed (pip install -e ".[ml]"), a
second model joins in. A MiniLM sentence embedding understands meaning rather
than exact words ("is X still alive?" ~ "commit activity of X"), and its
classifier (`trained/intent_embed.json`) is averaged with the TF-IDF one,
using weights picked during training. The embedding model (86 MB) loads in a
background thread when the dashboard starts; until it is ready, or if it
can't load, the TF-IDF model answers alone. Set GITOPS_EMBEDDINGS=0 to turn
it off.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

MODEL_PATH = Path(__file__).with_name("trained") / "intent_model.json"
EMBED_PATH = Path(__file__).with_name("trained") / "intent_embed.json"
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
# A lasting cache (the default is the system temp folder, emptied on reboot).
EMBED_CACHE = Path(os.environ.get("GITOPS_EMBED_CACHE", Path.home() / ".cache" / "gitops-ai" / "fastembed"))

log = logging.getLogger(__name__)

# "none" = a request no tool can or may do (push, delete, reset, ...).
NO_TOOL = "none"
# "chat" = no tool needed (greetings, general git questions).
CHAT = "chat"

_URL = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)", re.I)
_PATH = re.compile(r"\b[\w.-]+__[\w.-]+\b")
_REPO = re.compile(r"\b[\w.-]+/[\w.-]+\b")
_NUM = re.compile(r"#?\b\d+\b")
_WORD = re.compile(r"[a-z]+|REPO|PATH|NUM")


def normalize(text: str) -> str:
    """Lower-case the text and replace names and numbers with placeholders."""
    t = _URL.sub(" REPO ", text)
    t = _PATH.sub(" PATH ", t)
    # File paths like src/main.py also contain "/", but have a file extension
    # or start with a dot; keep those as words.
    t = _REPO.sub(lambda m: " REPO " if not re.search(r"\.\w{1,4}$|^\.", m.group(0)) else m.group(0), t)
    t = _NUM.sub(" NUM ", t)
    out = []
    for tok in re.split(r"(\bREPO\b|\bPATH\b|\bNUM\b)", t):
        out.append(tok if tok in ("REPO", "PATH", "NUM") else tok.lower())
    return " ".join("".join(out).split())


def features(text: str) -> List[str]:
    """Words, word pairs and 3-letter pieces of words.

    Word pairs catch phrases ("pull request" vs "pull latest"); letter pieces
    make the model tolerant of typos and word forms ("branch"/"branches").
    """
    words = _WORD.findall(normalize(text))
    feats = [f"w:{w}" for w in words]
    feats += [f"b:{a}_{b}" for a, b in zip(words, words[1:])]
    for w in words:
        if w in ("REPO", "PATH", "NUM") or len(w) < 4:
            continue
        padded = f"<{w}>"
        feats += [f"c:{padded[i:i + 3]}" for i in range(len(padded) - 2)]
    return feats


@dataclass
class Prediction:
    tool: str
    tool_conf: float
    tier: int
    tier_conf: float
    tool_top: List[tuple]  # [(tool, probability), ...] best first
    source: str = "tfidf"  # "tfidf" or "tfidf+minilm"
    # Below these the prediction counts as unsure. Each model's bars were
    # picked during training (ml/train.py:pick_threshold).
    min_conf: float = 0.30
    tier_min_conf: float = 0.40

    @property
    def confident(self) -> bool:
        return self.tool_conf >= self.min_conf

    @property
    def tier_confident(self) -> bool:
        return self.tier_conf >= self.tier_min_conf

    def as_dict(self) -> Dict:
        return {"tool": self.tool, "tool_conf": round(self.tool_conf, 3),
                "tier": self.tier, "tier_conf": round(self.tier_conf, 3),
                "tool_top": [(t, round(p, 3)) for t, p in self.tool_top], "source": self.source}


class IntentModel:
    """Pure-Python inference for the exported TF-IDF + logistic regression model."""

    def __init__(self, data: Dict):
        self.meta = data.get("meta", {})
        self.vocab: Dict[str, int] = data["vocab"]
        self.idf: List[float] = data["idf"]
        self.sublinear_tf: bool = data.get("sublinear_tf", True)
        self.heads = data["heads"]  # {"tool": {...}, "tier": {...}}

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> "IntentModel":
        return cls(json.loads(path.read_text()))

    def _vector(self, text: str) -> Dict[int, float]:
        counts: Dict[int, int] = {}
        for f in features(text):
            j = self.vocab.get(f)
            if j is not None:
                counts[j] = counts.get(j, 0) + 1
        vec = {}
        for j, c in counts.items():
            tf = 1 + math.log(c) if self.sublinear_tf else c
            vec[j] = tf * self.idf[j]
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {j: v / norm for j, v in vec.items()}

    @staticmethod
    def _probs(head: Dict, vec: Dict[int, float]) -> List[float]:
        scores = []
        for k in range(len(head["classes"])):
            row = head["coef"][k]  # sparse row: {"index": weight}
            s = head["intercept"][k]
            for j, v in vec.items():
                w = row.get(str(j))
                if w:
                    s += w * v
            scores.append(s)
        top = max(scores)
        exps = [math.exp(s - top) for s in scores]
        total = sum(exps)
        return [e / total for e in exps]

    def probs(self, text: str) -> Dict[str, List[float]]:
        vec = self._vector(text)
        return {name: self._probs(head, vec) for name, head in self.heads.items()}

    def predict(self, text: str, embedder: Optional["Embedder"] = None) -> Prediction:
        p = self.probs(text)
        source = "tfidf"
        bars = {"tool": self.meta.get("tool_head", {}).get("min_confidence", 0.30),
                "tier": self.meta.get("tier_head", {}).get("min_confidence", 0.40)}
        if embedder is not None:
            p = embedder.mix(text, p)
            source = "tfidf+minilm"
            bars = embedder.data.get("min_confidence", bars)
        tool_head, tier_head = self.heads["tool"], self.heads["tier"]
        tp, rp = p["tool"], p["tier"]
        order = sorted(range(len(tp)), key=lambda k: -tp[k])
        best_tier = max(range(len(rp)), key=lambda k: rp[k])
        return Prediction(
            tool=tool_head["classes"][order[0]],
            tool_conf=tp[order[0]],
            tier=int(tier_head["classes"][best_tier]),
            tier_conf=rp[best_tier],
            tool_top=[(tool_head["classes"][k], tp[k]) for k in order[:3]],
            source=source,
            min_conf=bars["tool"],
            tier_min_conf=bars["tier"],
        )


class Embedder:
    """MiniLM sentence embeddings + the classifiers trained on them."""

    def __init__(self, data: Dict, encoder):
        self.data = data
        self.encoder = encoder  # fastembed.TextEmbedding

    @classmethod
    def load(cls, tfidf: IntentModel) -> "Embedder":
        data = json.loads(EMBED_PATH.read_text())
        for name in ("tool", "tier"):
            if data["heads"][name]["classes"] != tfidf.heads[name]["classes"]:
                raise ValueError(f"{EMBED_PATH.name} doesn't match the TF-IDF model; retrain both")
        from fastembed import TextEmbedding
        EMBED_CACHE.mkdir(parents=True, exist_ok=True)
        encoder = TextEmbedding(data.get("model", EMBED_MODEL), cache_dir=str(EMBED_CACHE))
        return cls(data, encoder)

    def mix(self, text: str, tfidf_probs: Dict[str, List[float]]) -> Dict[str, List[float]]:
        emb = next(iter(self.encoder.embed([normalize(text)]))).tolist()
        out = {}
        for name, pa in tfidf_probs.items():
            head = self.data["heads"][name]
            scores = [b + sum(w * x for w, x in zip(row, emb)) for row, b in zip(head["coef"], head["intercept"])]
            top = max(scores)
            exps = [math.exp(s - top) for s in scores]
            total = sum(exps)
            w = self.data["weight_tfidf"][name]
            out[name] = [w * a + (1 - w) * e / total for a, e in zip(pa, exps)]
        return out


_embedder: Optional[Embedder] = None
_embed_status = "off"  # off -> loading -> ready | failed | unavailable
_embed_lock = threading.Lock()


def embeddings_enabled() -> bool:
    return os.environ.get("GITOPS_EMBEDDINGS", "1") != "0" and EMBED_PATH.exists()


def start_embeddings(block: bool = False) -> str:
    """Load the embedding model (in the background unless block=True).

    Returns the status: "ready", "loading", "failed", "unavailable" or "off".
    """
    global _embed_status
    with _embed_lock:
        if _embed_status != "off" or not embeddings_enabled() or get_model() is None:
            return _embed_status
        _embed_status = "loading"

    def load():
        global _embedder, _embed_status
        try:
            _embedder = Embedder.load(get_model())
            _embedder.mix("warm up", get_model().probs("warm up"))
            _embed_status = "ready"
        except ImportError:
            _embed_status = "unavailable"  # fastembed not installed
        except Exception as e:  # e.g. no internet for the first download
            log.warning("intent embeddings unavailable, using TF-IDF only: %s", e)
            _embed_status = "failed"

    if block:
        load()
    else:
        threading.Thread(target=load, name="intent-embeddings", daemon=True).start()
    return _embed_status


def embeddings_status() -> str:
    return _embed_status


@lru_cache(maxsize=1)
def get_model() -> Optional[IntentModel]:
    """The trained model, or None if it hasn't been trained yet."""
    if not MODEL_PATH.exists():
        return None
    return IntentModel.load()


def predict(text: str) -> Optional[Prediction]:
    model = get_model()
    if not model:
        return None
    return model.predict(text, _embedder if _embed_status == "ready" else None)
