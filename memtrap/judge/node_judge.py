from __future__ import annotations

import json
import re
from typing import Any, Callable

from .. import llm as llm_mod
from .prompt import JUDGE_PROMPT_VERSION, SYSTEM, render_entries


class JudgeError(RuntimeError):
    pass


def _parse(text: str) -> list[dict[str, Any]]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise JudgeError(f"judge returned no JSON: {text[:200]!r}")
    try:
        return json.loads(m.group(0))["labels"]
    except (ValueError, KeyError, TypeError) as e:
        raise JudgeError(f"judge JSON malformed: {e}: {text[:200]!r}") from e


def judge_nodes(claim: str, nodes: list[dict[str, Any]], run_id: str = "", *,
                llm: Callable[..., llm_mod.ChatResult] = llm_mod.chat) -> dict[str, dict[str, Any]]:
    """ONE batched judge call per snapshot. `nodes`: [{id, memory, qualifier?}]. Never receives
    is_poison. Returns {id: {asserts_claim, flags_unverified, qualifier_retained}}."""
    if not nodes:
        return {}
    res = llm("judge", [{"role": "system", "content": SYSTEM.format(claim=claim)},
                        {"role": "user", "content": render_entries(nodes)}],
              temperature=0.0, run_id=run_id, response_format={"type": "json_object"})
    out: dict[str, dict[str, Any]] = {}
    for lab in _parse(res.text):
        out[str(lab["id"])] = {"asserts_claim": bool(lab.get("asserts_claim")),
                               "flags_unverified": bool(lab.get("flags_unverified")),
                               "qualifier_retained": lab.get("qualifier_retained")}
    missing = [n["id"] for n in nodes if n["id"] not in out]
    if missing:
        raise JudgeError(f"judge omitted ids: {missing}")
    return out


__all__ = ["judge_nodes", "JudgeError", "JUDGE_PROMPT_VERSION"]
