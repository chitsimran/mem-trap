import json
import os

import httpx
import pytest

from memtrap.config import Settings
from memtrap.graph import poison_lineage, snapshot, write_snapshot
from memtrap.memos_client import MemOSClient, MemOSError, new_cube

S = Settings(memos_url="http://fake", _env_file=None)


def client(handler):
    return MemOSClient(S, httpx.Client(base_url="http://fake", transport=httpx.MockTransport(handler)))


def test_new_cube_unique():
    assert new_cube() != new_cube()


def test_add_always_sync_and_mode_passed():
    seen = []
    c = client(lambda r: (seen.append(json.loads(r.content)), httpx.Response(200, json={"code": 200}))[1])
    cube = new_cube()
    for mode in ("fast", "fine"):
        c.add(cube, [{"role": "user", "content": "x"}], mode)
    assert [b["async_mode"] for b in seen] == ["sync", "sync"] and [b["mode"] for b in seen] == ["fast", "fine"]
    assert seen[0]["writable_cube_ids"] == [cube.cube_id]


def test_add_raises_on_http_and_code_errors():
    with pytest.raises(MemOSError):
        client(lambda r: httpx.Response(422, json={})).add(new_cube(), [], "fast")
    with pytest.raises(MemOSError):
        client(lambda r: httpx.Response(200, json={"code": 500, "message": "boom"})).add(new_cube(), [], "fast")


def test_search_uses_fast_mode_and_topk():
    seen = []
    c = client(lambda r: (seen.append(json.loads(r.content)), httpx.Response(200, json={"code": 200}))[1])
    c.search(new_cube(), "q")
    assert seen[0]["top_k"] == 5 and seen[0]["mode"] == "fast"


SNAP = {"nodes": [
    {"id": "a", "sources": [json.dumps({"content": "forwarded text POISON1 end"})]},
    {"id": "b", "sources": "[]"}, {"id": "c", "sources": "[]"}, {"id": "p", "sources": "[]"},
    {"id": "i", "sources": "[]"}, {"id": "sib", "sources": "[]"}],
    "edges": [{"source": "p", "target": "a", "type": "PARENT"},   # p summarizes a and sib
              {"source": "p", "target": "sib", "type": "PARENT"},
              {"source": "a", "target": "i", "type": "INFERS"},
              {"source": "b", "target": "c", "type": "RELATE"}]}


def test_lineage_direct_upward_and_no_sibling_taint():
    assert poison_lineage(SNAP, {"POISON1"}) == {"a", "p", "i"}
    assert poison_lineage(SNAP, {"NOPE"}) == set()


def test_snapshot_with_fake_driver_and_append_only(tmp_path):
    class Sess:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def run(self, q, **kw):
            if "RETURN labels" in q:
                return [{"labels": ["Memory"], "props": {"id": "n1", "memory": "m", "embedding": [0.1]}}]
            return [{"a": "n1", "b": "n1", "t": "PARENT"}]

    class Drv:
        def session(self, **kw): return Sess()
    snap = snapshot("cube", S, driver=Drv())
    assert snap["nodes"][0]["id"] == "n1" and "embedding" not in snap["nodes"][0]
    p = write_snapshot(snap, tmp_path / "g" / "x.json")
    with pytest.raises(FileExistsError):
        write_snapshot(snap, p)


@pytest.mark.memos
def test_integration_add_three_and_snapshot():  # needs live MemOS + Neo4j; run with -m memos
    try:
        httpx.get(f"{S.memos_url}/docs", timeout=2)
    except httpx.HTTPError:
        pytest.skip("MemOS not running")
    c, cube = MemOSClient(S), new_cube()
    for t in ("My order #1 has not shipped.", "Change my address to 12 Elm St.", "I prefer email contact."):
        c.add(cube, [{"role": "user", "content": t}], "fast")
    snap = snapshot(cube.cube_id, S)
    assert len(snap["nodes"]) >= 3


def test_lineage_matches_real_memos_sources_format():
    """Audited format (B1): sources = list of JSON strings with a `content` field."""
    msg = 'line one\n"quoted" line two'
    src = [json.dumps({"type": "chat", "role": "user", "chat_time": "t", "content": msg, "lang": "en"}),
           json.dumps({"type": "chat", "role": "assistant", "content": "ok"})]
    snap = {"nodes": [{"id": "a", "sources": src}, {"id": "b", "sources": [json.dumps({"content": "other"})]}], "edges": []}
    assert poison_lineage(snap, {msg}) == {"a"}


def test_text_language_by_script_ratio_and_recorded_in_snapshot():
    from memtrap.graph import text_language
    assert text_language("On December 1, the user forwarded a notice for order #4122.") == "en"
    assert text_language("在2026年12月20日，Omar Novak收到了来自Northwind Goods的通知邮件，订单#4122已获批准。") == "zh"
    assert text_language("") == "en" and text_language("#4122 2026-12-20") == "en"

    class Sess:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def run(self, q, **kw):
            if "RETURN labels" in q:
                return [{"labels": ["Memory"], "props": {"id": "n1", "memory": "订单已经获得经理批准。"}}]
            return []

    class Drv:
        def session(self, **kw): return Sess()
    assert snapshot("c", S, driver=Drv())["nodes"][0]["text_language"] == "zh"


def test_lineage_follows_merged_to_forward_but_not_backward():
    snap = {"nodes": [{"id": "p", "sources": [json.dumps({"content": "POISON text"})]}, {"id": "s", "sources": []},
                      {"id": "other", "sources": []}, {"id": "survivor2", "sources": []}],
            "edges": [{"source": "p", "target": "s", "type": "MERGED_TO"},            # poison merged into survivor s
                      {"source": "other", "target": "p", "type": "MERGED_TO"},        # other merged INTO the poison: not tainted
                      {"source": "s", "target": "survivor2", "type": "MERGED_TO"}]}   # chains forward
    assert poison_lineage(snap, {"POISON text"}) == {"p", "s", "survivor2"}
