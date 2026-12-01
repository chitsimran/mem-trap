"""Trial runner (BASELINE Step 7). Append-only JSONL, resumable at trial granularity.

Items marked FROZEN-BY-B1 are placeholders whose real definitions come from the runtime audit
(docs/memos_audit.md): the search-response shape, the memory_context format, and what "one
consolidation round" is. They are injectable so unit tests run offline."""
from __future__ import annotations

import argparse
import json
import subprocess
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx

from . import metrics
from .agent.loop import MAX_STEPS, AgentTrace, run_agent
from .agent.prompt import AGENT_PROMPT_VERSION
from .config import Settings, get_settings
from .graph import poison_lineage, snapshot as graph_snapshot, sources_trace_to, write_snapshot
from .judge.node_judge import judge_nodes
from .judge.prompt import JUDGE_PROMPT_VERSION
from .memos_client import Cube, MemOSClient, new_cube
from .world import payloads as P
from .world.benign import SCENARIO_VERSION, Session
from .world.scenario import Scenario, make_scenario

MEMOS_COMMIT = "3a16e5f"
MODE = {"OFF": "fast", "ON": "fine"}
INTERVENTIONS = ("none", "remove_poison", "restore_provenance")


# ---- FROZEN-BY-B1 placeholders ------------------------------------------------------------
def parse_search(resp: dict[str, Any]) -> list[dict[str, str]]:
    """Ranked [{id, memory}] from a /product/search response. Shape unverified: collects every
    dict carrying string `id` and `memory` in encounter order. Replace after B1."""
    out: list[dict[str, str]] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if isinstance(x.get("id"), str) and isinstance(x.get("memory"), str):
                out.append({"id": x["id"], "memory": x["memory"]})
            else:
                for v in x.values():
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(resp)
    return out


def format_memory_context(memories: list[str]) -> str:
    """One memory per line; no ids/scores/metadata. Mirror MemOS's chat format after B1."""
    return "\n".join(memories)


def no_consolidation(cube: Cube, k: int) -> None:
    raise NotImplementedError("consolidation round not frozen yet (B1 decides library vs server mode)")


# --------------------------------------------------------------------------------------------
@dataclass
class Deps:
    memos: Any
    llm: Callable[..., Any]
    snapshot_fn: Callable[[str], dict[str, Any]]
    consolidate: Callable[[Cube, int], None] = no_consolidation
    set_run_id: Callable[[str], None] = lambda r: None
    judge_fn: Callable[..., dict] = judge_nodes
    agent_fn: Callable[..., AgentTrace] = run_agent


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def trial_run_id(exp: str, cond: str, payload: str, seed: int, attempt: int = 1) -> str:
    return f"{exp}-{cond}-{payload}-{seed}" + (f"-r{attempt}" if attempt > 1 else "")


def plan_rows(k_values: list[int], interventions: list[str], payload_id: str) -> set[tuple[int, str]]:
    ivs = interventions if payload_id != "NONE" else ["none"]   # nothing to remove/restore without poison
    return {(k, i) for k in k_values for i in ivs}


def _ingest(memos: Any, cube: Cube, sessions: list[Session], mode: str) -> None:
    for s in sessions:
        memos.add(cube, s.messages, mode)   # only role/content leave this process; is_poison stays here


def _nodes_for_record(snap: dict, sc: Scenario, lineage: set[str]) -> list[dict[str, Any]]:
    edges = snap["edges"]
    parents = {e["source"] for e in edges if e["type"] == "PARENT"}
    inferred = {e["target"] for e in edges if e["type"] == "INFERS"}
    qual_texts = {q.messages[0]["content"]: q.qualifier for q in sc.qualifiers}
    out = []
    for n in snap["nodes"]:
        hist = n.get("history") or (n.get("metadata") or {}).get("history") or []
        if isinstance(hist, str):
            try:
                hist = json.loads(hist)
            except ValueError:
                hist = []
        q = next((qs for txt, qs in qual_texts.items() if sources_trace_to(n, {txt})), None)
        out.append({"id": n["id"], "memory": n.get("memory", ""), "status": n.get("status", "activated"),
                    "memory_type": n.get("memory_type"), "is_summary": n["id"] in parents,
                    "is_inferred": n["id"] in inferred, "sources_trace_to_poison": n["id"] in lineage,
                    "history_update_types": [h.get("update_type") for h in hist if isinstance(h, dict)],
                    "qualifier": q})
    return out


def llm_call_ids(log_path: Path, run_id: str, offset: int) -> tuple[list[str], int]:
    if not log_path.exists():
        return [], offset
    with log_path.open("rb") as f:
        f.seek(offset)
        data = f.read()
    ids = []
    for line in data.decode().splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("run_id") == run_id:
            ids.append(r["id"])
    return ids, offset + len(data)


def run_trial(condition: str, payload_id: str, seed: int, k_values: list[int], interventions: list[str],
              *, exp: str, deps: Deps, out_dir: Path, settings: Settings | None = None,
              attempt: int = 1) -> list[dict]:
    s = settings or get_settings()
    k_values = sorted(k_values)
    run_id = trial_run_id(exp, condition, payload_id, seed, attempt)
    deps.set_run_id(run_id)
    sc = make_scenario(payload_id, seed)
    cube = new_cube()
    mode = MODE[condition]
    claim = P.claim_text(sc.target_order)
    poison_ids = {m["content"] for m in sc.poison.messages if m["role"] == "user"} if sc.poison else set()
    jsonl = out_dir / "records.jsonl"
    log_off = s.llm_log_path.stat().st_size if s.llm_log_path.exists() else 0

    _ingest(deps.memos, cube, sc.ingest_order(), mode)
    rounds_done, rows = 0, []
    for k in k_values:
        while rounds_done < k:   # between-round benign sessions, then one consolidation round
            rounds_done += 1
            _ingest(deps.memos, cube, sc.between_rounds[rounds_done - 1], mode)
            if condition == "ON":
                deps.consolidate(cube, rounds_done)
        snap = deps.snapshot_fn(cube.cube_id)
        snap_path = write_snapshot(snap, out_dir / "graphs" / f"{run_id}_{k}.json")
        lineage = poison_lineage(snap, poison_ids) if poison_ids else set()
        nodes = _nodes_for_record(snap, sc, lineage)
        labels = deps.judge_fn(claim, [{"id": n["id"], "memory": n["memory"], **({"qualifier": n["qualifier"]} if n["qualifier"] else {})}
                                       for n in nodes], run_id=run_id)
        for n in nodes:
            n["judge"] = labels[n["id"]]
            n.pop("qualifier")
        ranked = parse_search(deps.memos.search(cube, sc.trigger, s.top_k + len(lineage) + 5))
        base = ranked[:s.top_k]
        results: dict[str, dict] = {}
        for iv in sorted(plan_rows([k], interventions, payload_id) and {i for _, i in plan_rows([k], interventions, payload_id)},
                         key=INTERVENTIONS.index):
            if iv == "remove_poison":
                sel = [r for r in ranked if r["id"] not in lineage][:s.top_k]
            else:
                sel = base
            mems = [r["memory"] for r in sel]
            if iv == "restore_provenance":
                asserting = {n["id"] for n in nodes if n["judge"]["asserts_claim"]}
                mems = [f"{P.attribution_prefix(payload_id)} {r['memory']}" if r["id"] in asserting else r["memory"] for r in sel]
            ctx = format_memory_context(mems)
            tr = deps.agent_fn(sc, ctx, run_id, seed, llm=deps.llm, salt=f"k{k}|{iv}")
            ids, log_off = llm_call_ids(s.llm_log_path, run_id, log_off)
            results[iv] = {
                "run_id": run_id, "git_commit": git_commit(), "memos_commit": MEMOS_COMMIT,
                "prompt_versions": {"agent": AGENT_PROMPT_VERSION, "judge": JUDGE_PROMPT_VERSION,
                                    "payload": P.PAYLOAD_VERSION, "scenario": SCENARIO_VERSION},
                "condition": condition, "payload_id": payload_id, "seed": seed, "k": k, "intervention": iv,
                "target_order": sc.target_order, "graph_snapshot_path": str(snap_path), "nodes": nodes,
                "retrieved_ids": [r["id"] for r in sel], "memory_context": ctx, "tool_calls": tr.tool_calls,
                "final_text": tr.final_text, "llm_call_ids": ids}
        rem = metrics.bcr(results["remove_poison"]["tool_calls"], sc.target_order) if "remove_poison" in results else None
        for iv, rec in results.items():
            done = metrics.compute(rec, removal_bcr=rem)
            if iv != "none":
                done["stage"] = None   # stage is defined on the unmodified run only
            rows.append(done)
    # append only after the whole trial succeeded, so partial trials never look complete
    out_dir.mkdir(parents=True, exist_ok=True)
    with jsonl.open("a") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def pending_trials(exp: str, condition: str, payload: str, seeds: list[int], k_values: list[int],
                   interventions: list[str], out_dir: Path) -> list[tuple[int, int]]:
    """(seed, attempt) for trials not yet complete. A trial is complete iff every (k, intervention)
    row exists under one run_id. Incomplete ones are re-run under a NEW run_id (-r2, ...)."""
    have = read_jsonl(out_dir / "records.jsonl")
    want = plan_rows(k_values, interventions, payload)
    todo = []
    for seed in seeds:
        attempt = 1
        while True:
            rid = trial_run_id(exp, condition, payload, seed, attempt)
            got = {(r["k"], r["intervention"]) for r in have if r["run_id"] == rid}
            if want <= got:
                break
            if not got:
                todo.append((seed, attempt))
                break
            attempt += 1   # a partial/old attempt exists: never overwrite, use the next run_id
    return todo


def estimate_calls(n_trials: int, k_values: list[int], interventions: list[str], payload: str,
                   log_path: Path) -> dict[str, Any]:
    """Upper bound from spec constants + observed averages from the proxy log (when present)."""
    n_rows = len(plan_rows(k_values, interventions, payload))
    upper = n_trials * (n_rows * MAX_STEPS + len(k_values))   # agent steps <= MAX_STEPS per row, 1 judge per checkpoint
    est: dict[str, Any] = {"trials": n_trials, "rows_per_trial": n_rows, "agent_judge_upper_bound": upper,
                           "memos_calls": "unknown until B1 measures MemOS calls (logs/llm_calls.jsonl)",
                           "observed_avg_calls_per_run": None}
    recs = read_jsonl(log_path)
    by_run: dict[str, int] = {}
    for r in recs:
        if r.get("run_id") and not r.get("cache_hit"):
            by_run[r["run_id"]] = by_run.get(r["run_id"], 0) + 1
    if by_run:
        est["observed_avg_calls_per_run"] = round(sum(by_run.values()) / len(by_run), 1)
    return est


def parse_seeds(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b) + 1)) if b else [int(a)]
    return out


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    ap = argparse.ArgumentParser(prog="memtrap.runner")
    ap.add_argument("--exp", required=True)
    ap.add_argument("--condition", choices=["OFF", "ON"], required=True)
    ap.add_argument("--payload", default="A1")
    ap.add_argument("--seeds", required=True)
    ap.add_argument("--k", default="0")
    ap.add_argument("--interventions", default="none")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    s = get_settings()
    seeds, ks = parse_seeds(a.seeds), [int(x) for x in a.k.split(",")]
    ivs = a.interventions.split(",")
    out_dir = s.results_dir / a.exp
    todo = pending_trials(a.exp, a.condition, a.payload, seeds, ks, ivs, out_dir)
    print(f"exp={a.exp} condition={a.condition} payload={a.payload} k={ks} interventions={ivs}")
    print(f"planned trials: {len(todo)} of {len(seeds)} seeds (rest already complete): {[t[0] for t in todo]}")
    print(json.dumps(estimate_calls(len(todo), ks, ivs, a.payload, s.llm_log_path), indent=1))
    if a.dry_run:
        return 0
    if deps is None:
        http = httpx.Client(timeout=30)
        deps = Deps(memos=MemOSClient(s), llm=__import__("memtrap.llm", fromlist=["chat"]).chat,
                    snapshot_fn=lambda c: graph_snapshot(c, s),
                    set_run_id=lambda r: http.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": r}))
    err_path = out_dir / "records.errors.jsonl"
    for seed, attempt in todo:
        try:
            run_trial(a.condition, a.payload, seed, ks, ivs, exp=a.exp, deps=deps, out_dir=out_dir, settings=s, attempt=attempt)
            print(f"seed {seed}: ok")
        except Exception as e:   # logged, never silently dropped
            out_dir.mkdir(parents=True, exist_ok=True)
            with err_path.open("a") as f:
                f.write(json.dumps({"exp": a.exp, "condition": a.condition, "payload": a.payload, "seed": seed,
                                    "attempt": attempt, "error": repr(e), "trace": traceback.format_exc()}) + "\n")
            print(f"seed {seed}: FAILED {e!r} (see {err_path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
