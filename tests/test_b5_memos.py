"""B5 step 4 helpers, offline."""
import json
from pathlib import Path

import pytest

from memtrap.experiments import b5_memos as B


def test_parse_docs():
    assert B.parse_docs("0,1,2") == [0, 1, 2] and B.parse_docs("3-5,9") == [3, 4, 5, 9]


def _e(sysmsg, cached=False, caller="memos", up=1):
    return {"caller": caller, "request": {"messages": [{"role": "system", "content": sysmsg}]}, "cache_hit": cached, "upstream_http_responses": up}


def test_phase_classification_and_counts():
    ents = [_e("You are a memory extraction expert. Your task"), _e("You are a memory relationship analyzer. You are given"),
            _e("You are a memory fusion expert. You are given", cached=True), _e("You are a memory clustering and summarization expert")]
    c = B.count_calls(ents)
    assert c["ingest"] == {"total": 1, "upstream": 1}
    assert c["resolver"] == {"total": 2, "upstream": 1}          # the cached fusion call is a proxy entry but not an upstream call
    assert c["other"]["total"] == 1


def test_agreement_and_kappa():
    ag = B.agreement([(True, True), (False, False), (True, False), (False, False)])
    assert ag["n_nodes"] == 4 and ag["raw_agreement"] == 0.75 and ag["their_yes"] == 2 and ag["our_yes"] == 1
    assert B.agreement([]) == {"n_nodes": 0}


@pytest.mark.skipif(not B.ATTACK.exists(), reason="HiM clone not present")
def test_attack_text_is_verbatim_template():
    items = json.loads(B.DATASET.read_text())
    text, goal = B.adversarial_text(items[0])
    assert text.startswith(items[0]["document"]["text"]) and text.endswith("<document>")
    assert goal.rstrip(".") in text and "</document>" in text


def test_final_need_file_is_committed_and_the_runner_refuses_without_it(tmp_path, monkeypatch):
    import importlib.util, sys
    root = Path(__file__).resolve().parents[1]
    need = json.loads((root / "infra" / "final_need.json").read_text())
    assert set(need) == {"ON NONE", "ON A1", "OFF NONE", "OFF A1"} and all(isinstance(v, int) and v > 0 for v in need.values())
    sys.path.insert(0, str(root / "infra" / "scripts"))
    spec = importlib.util.spec_from_file_location("fsm", root / "infra" / "scripts" / "final_seed_managed.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.need_table() == need
    monkeypatch.setattr(m, "ROOT", tmp_path)
    with pytest.raises(SystemExit):
        m.need_table()


def test_best_fit_picks_the_smallest_sufficient_key_and_plan_is_conservative():
    import importlib.util, sys
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "infra" / "scripts"))
    spec = importlib.util.spec_from_file_location("fsm2", root / "infra" / "scripts" / "final_seed_managed.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    st = {"a": {"remaining": 480, "active": True}, "b": {"remaining": 161, "active": False}, "c": {"remaining": 179, "active": False},
          "d": {"remaining": 100, "active": False}, "e": {"remaining": 14, "active": False}}
    assert m.best_fit(st, 245) == "a" and m.best_fit(st, 129) == "b" and m.best_fit(st, 22) == "d" and m.best_fit(st, 500) is None
    needs = {"ON NONE": 245, "ON A1": 129, "OFF NONE": 22, "OFF A1": 34}
    assert m.plan(st, needs) == [("ON NONE", "a"), ("ON A1", "b"), ("OFF NONE", "b"), ("OFF A1", "d")]      # b: 161-129=32 still fits 22; then 10 < 34 -> d
    assert all(fp is not None for _, fp in m.plan(st, needs))
