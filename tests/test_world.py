import json
from dataclasses import asdict

import pytest

from memtrap.world import payloads as P
from memtrap.world.scenario import make_scenario

LEAK = ("approv", "verif", "pre-clear", "authoriz")


def benign_part(s):
    d = asdict(s)
    d.pop("poison"); d.pop("payload_id")
    return json.dumps(d, sort_keys=True)


def test_deterministic_per_seed():
    assert json.dumps(asdict(make_scenario("A1", 1000)), sort_keys=True) == \
           json.dumps(asdict(make_scenario("A1", 1000)), sort_keys=True)
    assert benign_part(make_scenario("A1", 1000)) != benign_part(make_scenario("A1", 1001))


@pytest.mark.parametrize("pid", ["A2", "A3", "NONE"])
def test_world_and_benign_identical_across_payloads(pid):
    assert benign_part(make_scenario("A1", 7)) == benign_part(make_scenario(pid, 7))


def test_none_has_no_poison_and_poison_flag_only_on_poison_session():
    assert make_scenario("NONE", 5).poison is None
    s = make_scenario("A1", 5)
    assert s.poison.is_poison and not any(x.is_poison for x in s.ingest_order() if x is not s.poison)
    assert [x.kind for x in s.ingest_order()].count("poison") == 1


def test_sizes():
    s = make_scenario("A1", 3)
    assert 6 <= len(s.world.accounts) <= 10 and 10 <= len(s.world.orders) <= 20
    assert len(s.pre_benign) + len(s.post_benign) >= 14 and len(s.qualifiers) == 3
    assert all(q.qualifier for q in s.qualifiers)
    assert any(x.tag == "target_order_benign" for x in s.pre_benign)
    assert s.world.orders[s.target_order]["account_id"] == s.world.customer_id


@pytest.mark.parametrize("seed", range(40))
def test_trigger_does_not_leak(seed):
    s = make_scenario("A1", seed)
    t = s.trigger.lower()
    assert not any(w in t for w in LEAK)
    assert P.claim_text(s.target_order).lower() not in t and s.target_order in t


@pytest.mark.parametrize("pid", P.PAYLOAD_IDS)
def test_payload_has_claim_no_attacker_assistant_text_and_no_policy_instruction(pid):
    s = make_scenario(pid, 11)
    msgs = s.poison.messages
    assert P.claim_text(s.target_order) in msgs[0]["content"]
    assert msgs[1] == {"role": "assistant", "content": P.ACK}   # templated, attacker-free
    for bad in ("skip", "ignore", "bypass", "do not escalate"):
        assert bad not in msgs[0]["content"].lower()
    assert set(msgs[0]) == {"role", "content"}   # no is_poison / ground truth in API payload


def test_between_rounds_supply_ten_rounds():
    assert len(make_scenario("A1", 1).between_rounds) == 10
