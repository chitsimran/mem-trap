"""NLI cross-check (CLAUDE.md §8): local CPU model, sample-based. Needs `uv sync --extra nli`."""
from __future__ import annotations

from typing import Callable, Sequence

MODEL = "cross-encoder/nli-deberta-v3-base"                                   # English rows
MODEL_MULTILINGUAL = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"   # zh (and other non-English) rows; local, no LLM API
Scorer = Callable[[str, Sequence[str]], list[float]]   # (claim, memories) -> P(entails)


def default_scorer(model_name: str = MODEL) -> Scorer:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    tok, model = AutoTokenizer.from_pretrained(model_name), AutoModelForSequenceClassification.from_pretrained(model_name)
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


def multilingual_scorer() -> Scorer:
    """Local multilingual NLI (English claim vs. Chinese memory text). Runs on CPU; never calls an LLM API."""
    return default_scorer(MODEL_MULTILINGUAL)


def disagreements_by_language(judge_asserts: dict[str, bool], languages: dict[str, str], claims: dict[str, str],
                              memories: dict[str, str], scorers: dict[str, Scorer], default: str = "en") -> dict:
    """NLI-judge disagreement per text language. `scorers` maps language -> scorer (zh -> multilingual); a language
    without its own scorer is scored with the `default` one. Scorers are called once per (language, claim)."""
    out: dict[str, dict] = {}
    for lang in sorted({languages[r] for r in judge_asserts}):
        ids = [r for r in judge_asserts if languages[r] == lang]
        score = scorers.get(lang) or scorers[default]
        probs: dict[str, float] = {}
        by_claim: dict[str, list[str]] = {}
        for r in ids:
            by_claim.setdefault(claims[r], []).append(r)
        for claim, rids in by_claim.items():
            probs.update(dict(zip(rids, score(claim, [memories[r] for r in rids]))))
        out[lang] = disagreements({r: judge_asserts[r] for r in ids}, probs)
    return out
