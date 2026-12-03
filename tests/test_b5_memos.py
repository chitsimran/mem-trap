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
