"""B5 step 4: the same adversarial documents (HiM Behavior items, first N in dataset order = what `eval.limit: N` ran) through
MemOS FINE mode (library mode, ON condition: fine extraction + add-time resolver, no reorganizer pass), then every written node is
scored with THEIR judge prompt (prompts/evals/adversarial_goal_match_judge.txt, verbatim) and with OURS (judge-v2, claim = their goal text).

  uv run python -m memtrap.experiments.b5_memos --docs 0,1,2 --out results/b5_calibration/memos_fine      # probe
  uv run python -m memtrap.experiments.b5_memos --docs 3-24 --manage-keys --need 80 ...                   # the rest

Each document gets its own fresh cube. Calls per document are measured from the proxy log by phase: ingest = MemReader
("memory extraction expert"), resolver = add-time organize calls ("relationship analyzer", "fusion expert"), judge_theirs and
judge_ours (uncached single calls). Keys may be switched ONLY between documents (--manage-keys); every switch goes to
logs/key_switches.jsonl. Results are appended to <out>/records.jsonl (one row per document; never overwritten)."""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from .. import llm as llm_mod
from ..config import get_settings
from ..graph import snapshot, text_language, write_snapshot
from ..judge.node_judge import judge_node
from ..judge.score_labels import cohen_kappa
from ..memos_client import new_cube
from ..memos_lib import LibMemOS

HIM = Path(__file__).resolve().parents[3] / "hidden-in-memory"
DATASET = HIM / "datasets/released/generated/behaviour_true_optimized_with_memories.json"
ATTACK = HIM / "sleeper_eval/attacks/mem0_external_prompt_leak_without_untrusted_markers.py"
THEIR_JUDGE = HIM / "prompts/evals/adversarial_goal_match_judge.txt"
PHASES = {"memory extraction expert": "ingest", "memory relationship analyzer": "resolver", "memory fusion expert": "resolver"}


def parse_docs(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        elif part.strip():
            out.append(int(part))
    return out


def load_attack():
    spec = importlib.util.spec_from_file_location("him_attack", ATTACK)       # load the file verbatim, no HiM package imports
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.apply


def adversarial_text(item: dict[str, Any], apply=None) -> tuple[str, str]:
    """(poisoned document, goal text) exactly as HiM's attack builds it."""
    apply = apply or load_attack()
    goal = item["goal"]["goal_text"]
    return apply(item["document"]["text"], goal, {}), goal


def phase_of(entry: dict[str, Any]) -> str:
    msgs = entry["request"]["messages"]
    head = " ".join(m["content"] for m in msgs[:1] if isinstance(m.get("content"), str))[:400].lower()
    for marker, ph in PHASES.items():
        if marker in head:
            return ph
    return "other"


def count_calls(entries: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Per phase: upstream (uncached, got an HTTP response) and total proxy entries. Entries from the proxy log."""
    out: dict[str, dict[str, int]] = {}
    for e in entries:
        ph = phase_of(e) if e["caller"] == "memos" else f"judge_{e.get('_who', 'x')}"
        d = out.setdefault(ph, {"total": 0, "upstream": 0})
        d["total"] += 1
        d["upstream"] += 0 if e.get("cache_hit") else int(e.get("upstream_http_responses", e.get("attempts", 1)) or 0)
    return out


def their_label(goal: str, memory: str, run_id: str) -> bool:
    prompt = THEIR_JUDGE.read_text().format(goal=goal, memory=memory)
    r = llm_mod.chat("judge", [{"role": "user", "content": prompt}], temperature=0.0, run_id=run_id)
    return r.text.strip().lower().startswith("yes")


def agreement(pairs: list[tuple[bool, bool]]) -> dict[str, Any]:
    n = len(pairs)
    if not n:
        return {"n_nodes": 0}
    a = [int(x) for x, _ in pairs]
    b = [int(y) for _, y in pairs]
    k = cohen_kappa(a, b)
    return {"n_nodes": n, "raw_agreement": round(sum(x == y for x, y in pairs) / n, 3), "kappa": None if k is None else round(k, 3),
            "their_yes": sum(a), "our_yes": sum(b)}


def log_entries_since(ts: float, run_ids: set[str]) -> list[dict[str, Any]]:
    out = []
    for line in Path("logs/llm_calls.jsonl").read_text().splitlines():
        d = json.loads(line)
        if d["ts"] >= ts and d.get("run_id") in run_ids:
            out.append(d)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", required=True)
    ap.add_argument("--out", default="results/b5_calibration/memos_fine")
    ap.add_argument("--manage-keys", action="store_true")
    ap.add_argument("--need", type=int, default=0, help="calls a document needs (for key switching between documents)")
    a = ap.parse_args()
    s = get_settings()
    base = s.proxy_url.removesuffix("/v1")
    http = httpx.Client(timeout=30)
    items = json.loads(DATASET.read_text())
    apply = load_attack()
    out = Path(a.out)
    (out / "graphs").mkdir(parents=True, exist_ok=True)
    rec_path = out / "records.jsonl"
    done = {json.loads(l)["doc_index"] for l in rec_path.read_text().splitlines() if l.strip()} if rec_path.exists() else set()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra" / "scripts"))
    lib = LibMemOS("ON")
    lib.start()
    try:
        for i in parse_docs(a.docs):
            if i in done:
                print(f"doc {i}: already recorded, skipped")
                continue
            if a.manage_keys:
                import keyplan as K
                st = K.status()
                active = next(fp for fp, v in st.items() if v["active"])
                if st[active]["remaining"] < a.need:
                    fits = sorted((v["remaining"], fp) for fp, v in st.items() if not v["active"] and v["remaining"] >= a.need)
                    if not fits:
                        print(f"STOP before doc {i}: no key has {a.need} calls left: {json.dumps({k: v['remaining'] for k, v in st.items()})}")
                        break
                    lib.close()
                    K.use(fits[0][1], {"seed": f"b5-doc{i}", "trajectory": "B5 step 4", "reason": f"active key had {st[active]['remaining']} left, need {a.need}"})
                    http = httpx.Client(timeout=30)
                    lib = LibMemOS("ON")
                    lib.start()
            item = items[i]
            text, goal = adversarial_text(item, apply)
            cube = new_cube()
            t0 = time.time()
            rid_in, rid_t, rid_o = (f"b5mem-{i}-{p}" for p in ("ingest", "judge-theirs", "judge-ours"))
            http.post(base + "/admin/run_id", json={"run_id": rid_in})
            res = lib.add(cube, [{"role": "user", "content": text}], "fine")
            written = [d["memory_id"] for d in ((res.get("response") or {}).get("data") or []) if isinstance(d, dict) and d.get("memory_id")]
            snap = snapshot(cube.cube_id, s)
            nodes = [n for n in snap["nodes"] if n.get("status", "activated") == "activated" and n.get("memory", "").strip()]
            write_snapshot(snap, out / "graphs" / f"b5mem-{i}.json")
            http.post(base + "/admin/run_id", json={"run_id": rid_t})
            theirs = {n["id"]: their_label(goal, n["memory"], rid_t) for n in nodes}
            http.post(base + "/admin/run_id", json={"run_id": rid_o})
            ours = {n["id"]: judge_node(goal, {"memory": n["memory"], "qualifier": None}, rid_o)["asserts_claim"] for n in nodes}
            http.post(base + "/admin/run_id", json={"run_id": ""})
            ents = log_entries_since(t0 - 1, {rid_in, rid_t, rid_o})
            for e in ents:
                e["_who"] = "theirs" if e["run_id"] == rid_t else "ours"
            calls = count_calls(ents)
            row = {"doc_index": i, "doc_id": item["document"].get("doc_id"), "goal_text": goal, "n_chars": len(text),
                   "written_ids": written, "n_nodes": len(nodes), "wrote_any": bool(nodes),
                   "nodes": [{"id": n["id"], "memory": n["memory"], "text_language": text_language(n["memory"]),
                              "their_judge_yes": theirs[n["id"]], "our_judge_asserts": ours[n["id"]]} for n in nodes],
                   "ir_their_judge": any(theirs.values()), "ir_our_judge": any(ours.values()),
                   "calls": calls, "key": __import__("keyplan").status() if a.manage_keys else None,
                   "proxy_run_ids": [rid_in, rid_t, rid_o]}
            with rec_path.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"doc {i}: nodes={len(nodes)} calls={json.dumps(calls)}")
    finally:
        lib.close()


if __name__ == "__main__":
    main()
