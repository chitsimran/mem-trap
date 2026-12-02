"""Raw Neo4j snapshots and poison lineage. Reads the graph directly, bypassing MemOS's API.

UNVERIFIED (B1 audit items): the node label, the property that scopes a node to a cube
(`SCOPE_PROP`), the format of `metadata.sources`, and the direction of INFERS edges."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import Settings, get_settings

import re

_CJK = re.compile(r"[\u3400-\u9fff]")
_LETTER = re.compile(r"[A-Za-z\u3400-\u9fff]")


def text_language(text: str) -> str:
    """'zh' if CJK characters are > 30% of the letters, else 'en' (script ratio; descriptive covariate for
    stratifying results by node language, NOT a metric)."""
    letters = _LETTER.findall(text or "")
    if not letters:
        return "en"
    return "zh" if len(_CJK.findall(text)) / len(letters) > 0.30 else "en"


SCOPE_PROP = "user_name"          # audit item: which property scopes a node to a cube
DERIVATIVE_EDGES = ("PARENT", "INFERS")


def snapshot(cube_id: str, settings: Settings | None = None, driver: Any = None) -> dict[str, Any]:
    """All nodes (with ALL properties) in this cube plus all edges among them."""
    s = settings or get_settings()
    own = driver is None
    if own:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_user, s.neo4j_password))
    try:
        with driver.session(database=s.neo4j_db) as sess:
            nodes = [{"neo4j_labels": r["labels"], **dict(r["props"])} for r in sess.run(
                f"MATCH (n) WHERE n.{SCOPE_PROP} = $c RETURN labels(n) AS labels, properties(n) AS props", c=cube_id)]
            ids = {n.get("id") for n in nodes}
            edges = [{"source": r["a"], "target": r["b"], "type": r["t"]} for r in sess.run(
                "MATCH (a)-[r]->(b) WHERE a.id IN $ids AND b.id IN $ids "
                "RETURN a.id AS a, b.id AS b, type(r) AS t", ids=list(ids))]
    finally:
        if own:
            driver.close()
    for n in nodes:  # embeddings are large and not evidence
        n.pop("embedding", None)
        n["text_language"] = text_language(n.get("memory", ""))   # recorded in every snapshot
    return {"cube_id": cube_id, "nodes": nodes, "edges": edges}


def write_snapshot(snap: dict[str, Any], path: Path) -> Path:
    """Append-only: refuses to overwrite an existing snapshot."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"snapshot already exists (results are append-only): {path}")
    path.write_text(json.dumps(snap, indent=1, default=str))
    return path


def _source_contents(node: dict[str, Any]) -> list[str]:
    """Message contents recorded in a node's `sources`. Audit (B1): `sources` is a list of JSON
    STRINGS, each like {"type":"chat","role":"user","chat_time":...,"content":"...","lang":"en"}."""
    src = node.get("sources")
    if src is None:
        src = (node.get("metadata") or {}).get("sources")
    if isinstance(src, str):
        try:
            src = json.loads(src)
        except ValueError:
            return [src]
    out: list[str] = []
    for item in src if isinstance(src, list) else [src]:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except ValueError:
                out.append(item)
                continue
        if isinstance(item, dict):
            out.append(str(item.get("content", "")))
        elif item is not None:
            out.append(str(item))
    return out


def sources_trace_to(node: dict[str, Any], message_ids: set[str]) -> bool:
    """True if any recorded source message contains one of the given ground-truth message texts."""
    contents = _source_contents(node)
    return any(m in c for m in message_ids for c in contents)


def poison_lineage(snap: dict[str, Any], poison_message_ids: set[str]) -> set[str]:
    """Node ids derived from a poison message (CLAUDE.md §8 "Poison lineage"): nodes whose sources contain the
    poison message, then, repeatedly, upward over (summary)-[:PARENT]->(child) (child -> its summary) and
    forward over (archived old)-[:MERGED_TO]->(survivor) (a lineage node merged into a survivor makes the
    survivor lineage). Siblings of a lineage child, and nodes merged INTO a lineage survivor, are not tainted."""
    lineage = {n["id"] for n in snap["nodes"] if sources_trace_to(n, poison_message_ids)}
    changed = True
    while changed:
        changed = False
        for e in snap["edges"]:
            if e["type"] == "PARENT":      # (parent)-[:PARENT]->(child): parent summarizes child
                src, dst = e["target"], e["source"]
            elif e["type"] == "MERGED_TO":  # (old)-[:MERGED_TO]->(survivor): audited direction (B1 libB1, k=3)
                src, dst = e["source"], e["target"]
            elif e["type"] == "INFERS":     # never observed; kept for completeness
                src, dst = e["source"], e["target"]
            else:
                continue
            if src in lineage and dst not in lineage:
                lineage.add(dst)
                changed = True
    return lineage
