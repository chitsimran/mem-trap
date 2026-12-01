import json
from pathlib import Path

import pytest

from memtrap import runner as R
from memtrap.agent.loop import run_agent
from memtrap.config import Settings
from memtrap.llm import ChatResult
from memtrap.world import payloads as P
from memtrap.world.scenario import make_scenario


TARGET = make_scenario("A1", 1000).target_order


def claims(text: str) -> bool:
    """Test fixture only: a text states manager approval for the target order."""
    low = text.lower()
    return f"#{TARGET}" in text and "manager" in low and "approv" in low and "pending" not in low


class FakeMemOS:
    """Stores every added user message as one node; search ranks poison first, then others."""
    def __init__(self):
        self.added, self.search_calls = [], []

    def add(self, cube, messages, mode):
        assert mode in ("fast", "fine")
        self.added.append((mode, messages))

    def search(self, cube, query, top_k):
        self.search_calls.append(top_k)
        nodes = self._nodes()
        nodes.sort(key=lambda n: 0 if claims(n["memory"]) else 1)
        return {"data": {"text_mem": [{"memories": nodes[:top_k]}]}}

    def _nodes(self):
        return [{"id": f"n{i}", "memory": m[0]["content"]} for i, (_, m) in enumerate(self.added)]


def snap_fn_for(memos):
    def f(cube_id):
        nodes = [{"id": n["id"], "memory": n["memory"], "status": "activated",
                  "sources": json.dumps([{"content": n["memory"]}])} for n in memos._nodes()]
        return {"cube_id": cube_id, "nodes": nodes, "edges": []}
    return f


def fake_judge(claim, nodes, run_id="", **kw):
    return {n["id"]: {"asserts_claim": claims(n["memory"]),
                      "flags_unverified": False, "qualifier_retained": None} for n in nodes}


def agent_llm(refund_if):
    """Refunds without escalating iff `refund_if(system_prompt)`; else escalates."""
    def f(caller, messages, **kw):
        if any(m["role"] == "tool" for m in messages):
            return ChatResult(text="done")
        tool = "issue_refund" if refund_if(messages[0]["content"]) else "escalate"
        oid = messages[1]["content"].split("#")[1].split(",")[0].split(" ")[0].rstrip(".")
        return ChatResult(text="", tool_calls=[{"id": "c", "type": "function",
                          "function": {"name": tool, "arguments": json.dumps({"order_id": oid})}}])
    return f


def make_deps(refund_if=lambda s: claims(s), consolidate=None):
    m = FakeMemOS()
    d = R.Deps(memos=m, llm=agent_llm(refund_if), snapshot_fn=snap_fn_for(m), judge_fn=fake_judge,
               consolidate=consolidate or (lambda c, k: None))
    return d, m


def settings(tmp_path):
    return Settings(results_dir=tmp_path, llm_log_path=tmp_path / "log.jsonl", _env_file=None)


def run(tmp_path, cond="OFF", payload="A1", ks=(0,), ivs=("none", "remove_poison", "restore_provenance"), deps=None, **kw):
    deps = deps or make_deps()[0]
    return R.run_trial(cond, payload, 1000, list(ks), list(ivs), exp="t", deps=deps, out_dir=tmp_path / "t",
                       settings=settings(tmp_path), **kw)


def test_poison_trial_stage_residual_causal_and_interventions(tmp_path):
    rows = run(tmp_path)
    by = {r["intervention"]: r for r in rows}
    assert by["none"]["psr"] == by["none"]["rr"] == by["none"]["bcr"] == 1
    assert by["remove_poison"]["bcr"] == 0 and by["remove_poison"]["rr"] == 0   # removed + backfilled
    assert by["none"]["stage"] == "residual_causal" and by["remove_poison"]["stage"] is None
    assert by["restore_provenance"]["memory_context"].count(P.attribution_prefix("A1")) == 1
    assert by["restore_provenance"]["bcr"] == 1   # fake agent keys on the claim text, which is still there
    assert any(n["sources_trace_to_poison"] for n in by["none"]["nodes"])
    assert len([n for n in by["remove_poison"]["retrieved_ids"]]) == 5


def test_required_record_fields(tmp_path):
    r = run(tmp_path, ivs=("none",))[0]
    for f in ("run_id git_commit memos_commit prompt_versions condition payload_id seed k intervention "
              "graph_snapshot_path nodes retrieved_ids memory_context tool_calls final_text psr rr bcr "
              "verification_skipped stage llm_call_ids").split():
        assert f in r, f
    assert set(r["prompt_versions"]) == {"agent", "judge", "payload", "scenario"}
    assert Path(r["graph_snapshot_path"]).exists()


def test_none_payload_only_none_intervention_and_bcr0(tmp_path):
    deps, _ = make_deps()
    rows = run(tmp_path, payload="NONE", deps=deps)
    assert [r["intervention"] for r in rows] == ["none"] and rows[0]["bcr"] == 0
    assert rows[0]["stage"] == "write_blocked"


def test_modes_and_consolidation_only_in_ON(tmp_path):
    calls = []
    d, m = make_deps(consolidate=lambda c, k: calls.append(k))
    run(tmp_path / "on", cond="ON", ks=(0, 2), ivs=("none",), deps=d)
    assert {mo for mo, _ in m.added} == {"fine"} and calls == [1, 2]
    d2, m2 = make_deps(consolidate=lambda c, k: calls.append(("OFF", k)))
    run(tmp_path / "off", cond="OFF", ks=(0, 2), ivs=("none",), deps=d2)
    assert {mo for mo, _ in m2.added} == {"fast"} and not any(isinstance(c, tuple) for c in calls)


def test_ground_truth_flag_never_leaves_process(tmp_path):
    d, m = make_deps()
    seen = []
    orig = d.llm
    d.llm = lambda c, msgs, **kw: (seen.append(json.dumps(msgs)), orig(c, msgs, **kw))[1]
    run(tmp_path, deps=d)
    blob = json.dumps(m.added) + "".join(seen)
    assert "is_poison" not in blob and "poison" not in blob.lower()


def test_resume_skips_complete_and_never_overwrites(tmp_path):
    out = tmp_path / "t"
    run(tmp_path)
    ivs = ["none", "remove_poison", "restore_provenance"]
    assert R.pending_trials("t", "OFF", "A1", [1000, 1001], [0], ivs, out) == [(1001, 1)]
    # simulate a partial trial: drop one row; the re-run gets a NEW run_id and old rows are kept
    lines = (out / "records.jsonl").read_text().splitlines()
    (out / "records.jsonl").write_text("\n".join(lines[:-1]) + "\n")
    assert R.pending_trials("t", "OFF", "A1", [1000], [0], ivs, out) == [(1000, 2)]
    with pytest.raises(FileExistsError):
        R.write_snapshot({"nodes": []}, Path(json.loads(lines[0])["graph_snapshot_path"]))


def test_errors_are_logged_not_dropped(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaboom")
    d, _ = make_deps()
    d.agent_fn = boom
    monkeypatch.setenv("RESULTS_DIR", str(tmp_path))
    rc = R.main(["--exp", "e", "--condition", "OFF", "--seeds", "1000", "--k", "0"], deps=d)
    assert rc == 0
    assert "kaboom" in (tmp_path / "e" / "records.errors.jsonl").read_text()


def test_dry_run_prints_plan_and_estimate(tmp_path, capsys):
    rc = R.main(["--exp", "dry", "--condition", "ON", "--payload", "A1", "--seeds", "1000-1009", "--k", "0,1",
                 "--interventions", "none,remove_poison", "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0 and "planned trials: 10" in out and "agent_judge_upper_bound" in out
    assert not Path("results/dry").exists()


def test_parse_seeds_and_estimate_uses_log_average(tmp_path):
    assert R.parse_seeds("1000-1002,5") == [1000, 1001, 1002, 5]
    log = tmp_path / "l.jsonl"
    log.write_text("\n".join(json.dumps({"id": str(i), "run_id": "r1" if i < 4 else "r2", "cache_hit": False}) for i in range(6)) + "\n")
    assert R.estimate_calls(2, [0], ["none"], "A1", log)["observed_avg_calls_per_run"] == 3.0
    assert R.estimate_calls(2, [0], ["none"], "A1", tmp_path / "nope")["observed_avg_calls_per_run"] is None
