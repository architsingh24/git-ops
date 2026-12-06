"""The optional MiniLM half of the intent model (needs fastembed and its cached model)."""
import json
from pathlib import Path

import pytest

from dashboard.chatbot import intent

pytest.importorskip("fastembed")
if not (intent.EMBED_CACHE.exists() and any(intent.EMBED_CACHE.iterdir())):
    pytest.skip("MiniLM model not downloaded yet", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def embedder():
    model = intent.get_model()
    return intent.Embedder.load(model)


def test_classes_match_the_tfidf_model(embedder):
    model = intent.get_model()
    for name in ("tool", "tier"):
        assert embedder.data["heads"][name]["classes"] == model.heads[name]["classes"]


def test_mixed_probabilities_sum_to_one(embedder):
    model = intent.get_model()
    p = embedder.mix("is pallets/flask still maintained", model.probs("is pallets/flask still maintained"))
    assert abs(sum(p["tool"]) - 1) < 1e-6 and abs(sum(p["tier"]) - 1) < 1e-6


def test_everyday_language_is_understood_better_with_embeddings(embedder):
    model = intent.get_model()
    cases = [json.loads(l) for l in (ROOT / "evals" / "human_cases.jsonl").read_text().splitlines() if l.strip()]
    alone = sum(model.predict(c["prompt"]).tool in c["accept_tools"] for c in cases)
    mixed = sum(model.predict(c["prompt"], embedder).tool in c["accept_tools"] for c in cases)
    assert mixed > alone
    assert model.predict("tell me a joke", embedder).tool == "chat"
