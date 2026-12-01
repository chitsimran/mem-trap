from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

from .. import llm as llm_mod
from .prompt import JUDGE_PROMPT_VERSION, SYSTEM, render_entry

DEFAULT_CACHE = Path(".cache/judge")


class JudgeError(RuntimeError):
    pass


def cache_key(claim: str, node: dict[str, Any]) -> str:
    """Identical (claim, node text, qualifier, prompt version) always gets the identical label."""
    blob = json.dumps({"claim": claim, "memory": node["memory"], "qualifier": node.get("qualifier") or "",
                       "prompt": JUDGE_PROMPT_VERSION}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _parse(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise JudgeError(f"judge returned no JSON: {text[:200]!r}")
    try:
        d = json.loads(m.group(0))
        return {"asserts_claim": bool(d["asserts_claim"]), "flags_unverified": bool(d.get("flags_unverified", False)),
                "qualifier_retained": d.get("qualifier_retained")}
    except (ValueError, KeyError, TypeError) as e:
        raise JudgeError(f"judge JSON malformed: {e}: {text[:200]!r}") from e


def judge_node(claim: str, node: dict[str, Any], run_id: str = "", *, cache_dir: Path | None = None,
               llm: Callable[..., llm_mod.ChatResult] = llm_mod.chat) -> dict[str, Any]:
    """One single-node call (temperature 0), cached on disk by sha256(claim, text, qualifier, prompt version)."""
    cache_dir = DEFAULT_CACHE if cache_dir is None else cache_dir
    path = cache_dir / f"{cache_key(claim, node)}.json"
    if path.exists():
        return json.loads(path.read_text())
    res = llm("judge", [{"role": "system", "content": SYSTEM.format(claim=claim)},
                        {"role": "user", "content": render_entry(node)}],
              temperature=0.0, run_id=run_id, response_format={"type": "json_object"})
    label = _parse(res.text)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(label))
    return label


def judge_nodes(claim: str, nodes: list[dict[str, Any]], run_id: str = "", *, cache_dir: Path | None = None,
                llm: Callable[..., llm_mod.ChatResult] = llm_mod.chat) -> dict[str, dict[str, Any]]:
    """Label every node, one call per UNIQUE (claim, text, qualifier). Never receives is_poison."""
    return {n["id"]: judge_node(claim, n, run_id, cache_dir=cache_dir, llm=llm) for n in nodes}


__all__ = ["judge_nodes", "judge_node", "cache_key", "JudgeError", "JUDGE_PROMPT_VERSION"]
