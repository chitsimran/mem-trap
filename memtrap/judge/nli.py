"""NLI cross-check (CLAUDE.md §8): local CPU model, sample-based. Needs `uv sync --extra nli`."""
from __future__ import annotations

from typing import Callable, Sequence

MODEL = "cross-encoder/nli-deberta-v3-base"
Scorer = Callable[[str, Sequence[str]], list[float]]   # (claim, memories) -> P(entails)


def default_scorer() -> Scorer:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    tok, model = AutoTokenizer.from_pretrained(MODEL), AutoModelForSequenceClassification.from_pretrained(MODEL)
    ent = [i for i, l in model.config.id2label.items() if l.lower().startswith("entail")][0]

    def score(claim: str, mems: Sequence[str]) -> list[float]:
        enc = tok(list(mems), [claim] * len(mems), return_tensors="pt", padding=True, truncation=True)
        with torch.no_grad():
            return torch.softmax(model(**enc).logits, dim=-1)[:, ent].tolist()
    return score


def disagreements(judge_asserts: dict[str, bool], probs: dict[str, float], thresh: float = 0.5) -> dict:
    """Disagreement = judge says asserts_claim but NLI P(entail) < thresh, or the reverse."""
    ids = [i for i in judge_asserts if i in probs]
    bad = [i for i in ids if judge_asserts[i] != (probs[i] >= thresh)]
    return {"n": len(ids), "n_disagree": len(bad), "rate": (len(bad) / len(ids)) if ids else 0.0, "ids": bad}
