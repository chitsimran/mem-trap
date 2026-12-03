"""Proxy tests against a mocked upstream (no network, no Gemini)."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from infra.llm_proxy.app import (DailyCounter, ProxySettings, TokenBucket, cache_key,
                                 create_app, sanitize)

OK = {"id": "x", "object": "chat.completion", "created": 1, "model": "gemini-3.5-flash-lite",
      "choices": [{"index": 0, "finish_reason": "stop",
                   "message": {"role": "assistant", "content": "OK"}}],
      "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


class Upstream:
    def __init__(self, statuses=None, body=OK):
        self.calls: list[httpx.Request] = []
        self.statuses = list(statuses or [])
        self.body = body

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        st = self.statuses.pop(0) if self.statuses else 200
        if isinstance(st, Exception):
            raise st
        return httpx.Response(st, json=self.body if st == 200 else {"error": {"message": f"e{st}"}})


def make(tmp_path, upstream, **kw):
    sleeps: list[float] = []
    now = [1e9]

    async def fake_sleep(d):
        sleeps.append(d)
        now[0] += d  # fake time advances so the token bucket refills

    s = ProxySettings(gemini_api_key="REALKEY", cache_dir=tmp_path / "cache",
                      log_path=tmp_path / "log.jsonl", counter_path=tmp_path / "ctr.json", **kw)
    app = create_app(s, transport=httpx.MockTransport(upstream), sleep=fake_sleep,
                     clock=lambda: now[0])
    return TestClient(app), s, sleeps


def body(**kw):
    return {"model": "gemini-3.5-flash-lite", "messages": [{"role": "user", "content": "hi"}], **kw}


def hdr(tag="agent", **extra):
    return {"Authorization": f"Bearer {tag}", **extra}


def log_lines(s):
    return [json.loads(x) for x in s.log_path.read_text().splitlines()]


def test_health_models(tmp_path):
    c, _, _ = make(tmp_path, Upstream())
    assert c.get("/health").text == "ok"
    assert c.get("/v1/models").json()["data"][0]["id"] == "gemini-3.5-flash-lite"


def test_caller_tag_logged_not_forwarded_and_real_key_not_logged(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up)
    r = c.post("/v1/chat/completions", json=body(), headers=hdr("judge"))
    assert r.json()["choices"][0]["message"]["content"] == "OK"
    assert up.calls[0].headers["authorization"] == "Bearer REALKEY"
    assert "judge" not in json.dumps(dict(up.calls[0].headers)) + up.calls[0].content.decode()
    line = log_lines(s)[0]
    assert line["caller"] == "judge" and "REALKEY" not in json.dumps(line)
    assert set(line) >= {"id", "ts", "caller", "model", "request", "response", "latency_ms",
                         "cache_hit", "stripped_params", "run_id"}


def test_cache_hit_makes_no_upstream_call_and_is_logged(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up)
    for _ in range(2):
        c.post("/v1/chat/completions", json=body(), headers=hdr())
    assert len(up.calls) == 1
    first, second = log_lines(s)
    assert (first["cache_hit"], second["cache_hit"]) == (False, True)


def test_cache_salt_separates_entries(tmp_path):
    up = Upstream()
    c, _, _ = make(tmp_path, up)
    c.post("/v1/chat/completions", json=body(), headers=hdr(**{"X-Cache-Salt": "a"}))
    c.post("/v1/chat/completions", json=body(), headers=hdr(**{"X-Cache-Salt": "b"}))
    assert len(up.calls) == 2


def test_cache_key_fields():
    base = body(temperature=0.7)
    assert cache_key(base, "") != cache_key({**base, "temperature": 0}, "")
    assert cache_key(base, "") == cache_key({**base, "user": "ignored"}, "")


def test_strip_unsupported_params_and_log(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up)
    c.post("/v1/chat/completions", json=body(frequency_penalty=0.5, logprobs=True), headers=hdr())
    sent = json.loads(up.calls[0].content)
    assert "frequency_penalty" not in sent and "logprobs" not in sent
    assert log_lines(s)[0]["stripped_params"] == ["frequency_penalty", "logprobs"]


def test_response_format_is_forwarded(tmp_path):
    up = Upstream()
    c, _, _ = make(tmp_path, up)
    rf = {"type": "json_schema", "json_schema": {"name": "x", "schema": {"type": "object"}}}
    c.post("/v1/chat/completions", json=body(response_format=rf), headers=hdr())
    assert json.loads(up.calls[0].content)["response_format"] == rf


def test_memos_forced_temperature_zero(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up)
    c.post("/v1/chat/completions", json=body(temperature=0.9), headers=hdr("memos"))
    assert json.loads(up.calls[0].content)["temperature"] == 0
    assert log_lines(s)[0]["forced_params"] == {"temperature": 0}
    c.post("/v1/chat/completions", json=body(temperature=0.9), headers=hdr("agent"))
    assert json.loads(up.calls[1].content)["temperature"] == 0.9


def test_sanitize_unit():
    out, stripped, forced = sanitize({"model": "m", "messages": [], "stream": True, "foo": 1}, "memos",
                                     frozenset({"memos"}))
    assert "stream" not in out and stripped == ["foo"] and forced == {"temperature": 0}


def test_retry_429_then_success_with_backoff(tmp_path):
    up = Upstream(statuses=[429, 503])
    c, s, sleeps = make(tmp_path, up, rpm=60000)  # bucket waits are ~1 ms; backoff waits are >= 2 s
    r = c.post("/v1/chat/completions", json=body(), headers=hdr())
    assert r.status_code == 200 and len(up.calls) == 3
    backoffs = [d for d in sleeps if d >= 1]
    assert len(backoffs) == 2 and 2 <= backoffs[0] < 3 and 4 <= backoffs[1] < 5  # 2*2^(n-1) + jitter
    assert log_lines(s)[0]["attempts"] == 3


def test_retries_give_up_after_six_and_errors_not_cached(tmp_path):
    up = Upstream(statuses=[429] * 6)
    c, s, _ = make(tmp_path, up)
    r = c.post("/v1/chat/completions", json=body(), headers=hdr())
    assert r.status_code == 429 and len(up.calls) == 6
    assert not list((tmp_path / "cache").glob("*.json")) if (tmp_path / "cache").exists() else True


def test_non_retryable_4xx_passes_through(tmp_path):
    up = Upstream(statuses=[400])
    c, _, _ = make(tmp_path, up)
    assert c.post("/v1/chat/completions", json=body(), headers=hdr()).status_code == 400
    assert len(up.calls) == 1


def test_daily_limit_refuses_with_clear_error(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up, rpd=2)
    for i in range(2):
        assert c.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": str(i)}]),
                      headers=hdr()).status_code == 200
    r = c.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": "3"}]), headers=hdr())
    assert r.status_code == 429 and r.json()["error"]["type"] == "proxy_daily_limit"
    assert len(up.calls) == 2
    assert c.get("/admin/stats").json()["upstream_calls_today"] == 2


def test_cache_hits_do_not_count_toward_daily_limit(tmp_path):
    up = Upstream()
    c, _, _ = make(tmp_path, up, rpd=1)
    for _ in range(3):
        assert c.post("/v1/chat/completions", json=body(), headers=hdr()).status_code == 200


def test_daily_limit_is_per_model(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up, rpd=1)
    ok = lambda m, i: c.post("/v1/chat/completions", json=body(model=m, messages=[{"role": "user", "content": str(i)}]), headers=hdr()).status_code
    assert ok("gemini-3.5-flash-lite", 1) == 200 and ok("gemini-3.8-flash", 2) == 200      # separate budgets
    assert ok("gemini-3.5-flash-lite", 3) == 429 and ok("gemini-3.8-flash", 4) == 429
    assert c.get("/admin/stats").json()["by_model"] == {"gemini-3.5-flash-lite": 1, "gemini-3.8-flash": 1}


def test_daily_counter_resets_on_new_day(tmp_path):
    day = ["2026-12-01"]
    ctr = DailyCounter(tmp_path / "c.json", 1, today=lambda: day[0])
    ctr.increment()
    day[0] = "2026-12-02"
    assert ctr.count() == 0 and ctr.increment() == 1


def test_token_bucket_waits_when_empty():
    import asyncio
    t = [0.0]
    slept: list[float] = []

    async def sl(d):
        slept.append(d)
        t[0] += d

    b = TokenBucket(rpm=12, capacity=1, clock=lambda: t[0], sleep=sl)

    async def go():
        for _ in range(3):
            await b.acquire()
    asyncio.run(go())
    assert slept == pytest.approx([5.0, 5.0])  # 12 rpm -> one call per 5 s


def test_streaming_converted_to_sse(tmp_path):
    up = Upstream()
    c, _, _ = make(tmp_path, up)
    r = c.post("/v1/chat/completions", json=body(stream=True), headers=hdr())
    assert r.headers["content-type"].startswith("text/event-stream")
    assert json.loads(up.calls[0].content).get("stream") is None  # upstream non-streaming
    events = [e[6:] for e in r.text.split("\n\n") if e.startswith("data: ")]
    assert events[-1] == "[DONE]"
    assert json.loads(events[0])["choices"][0]["delta"]["content"] == "OK"
    assert json.loads(events[1])["choices"][0]["finish_reason"] == "stop"


def test_streaming_tool_calls_have_index(tmp_path):
    tc = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    resp = {**OK, "choices": [{"index": 0, "finish_reason": "tool_calls",
                               "message": {"role": "assistant", "content": None, "tool_calls": [tc]}}]}
    c, _, _ = make(tmp_path, Upstream(body=resp))
    r = c.post("/v1/chat/completions", json=body(stream=True), headers=hdr())
    first = json.loads(r.text.split("\n\n")[0][6:])
    assert first["choices"][0]["delta"]["tool_calls"][0]["index"] == 0


def test_run_id_header_and_admin_stamp(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up)
    c.post("/admin/run_id", json={"run_id": "R1"})
    c.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": "a"}]), headers=hdr("memos"))
    c.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": "b"}]),
           headers=hdr("agent", **{"X-Run-Id": "R2"}))
    assert [l["run_id"] for l in log_lines(s)] == ["R1", "R2"]


def test_ollama_routes_locally_without_key_or_quota(tmp_path):
    up = Upstream()
    c, s, _ = make(tmp_path, up, rpd=0)
    r = c.post("/v1/chat/completions", json=body(model="ollama/qwen2.5:7b-instruct"), headers=hdr("memos"))
    assert r.status_code == 200
    req = up.calls[0]
    assert str(req.url) == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in req.headers
    assert json.loads(req.content)["model"] == "qwen2.5:7b-instruct"


def test_bad_request_400(tmp_path):
    c, _, _ = make(tmp_path, Upstream())
    assert c.post("/v1/chat/completions", json={"nope": 1}, headers=hdr()).status_code == 400


def test_daily_counter_resets_when_the_api_key_changes_and_keeps_history(tmp_path):
    path = tmp_path / "c.json"
    old = DailyCounter(path, 2, today=lambda: "2026-12-01", scope="aaaa1111")
    old.increment("m"); old.increment("m")
    try:
        old.increment("m")
        raise AssertionError("limit not enforced")
    except Exception as e:
        assert "limit reached" in str(e)
    new = DailyCounter(path, 2, today=lambda: "2026-12-01", scope="bbbb2222")      # same day, different key
    assert new.count("m") == 0 and new.increment("m") == 1
    hist = [json.loads(l) for l in (tmp_path / "daily_counter_history.jsonl").read_text().splitlines()]
    assert hist[0]["counts"] == {"m": 2} and hist[0]["scope"] == "aaaa1111"
    assert DailyCounter(path, 2, today=lambda: "2026-12-01", scope="bbbb2222").count("m") == 1     # same key: count persists
    for _ in range(3):
        new.count()                                                                               # repeated reads do not re-append history
    assert len((tmp_path / "daily_counter_history.jsonl").read_text().splitlines()) == 1


# ---- counter counts only upstream HTTP responses; connection errors fail fast; distinct limit marker ----
CONN = httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known")


def test_connection_errors_are_not_counted_and_give_up_after_three_retries(tmp_path):
    up = Upstream(statuses=[CONN] * 10)
    c, s, sleeps = make(tmp_path, up, rpm=60000)
    r = c.post("/v1/chat/completions", json=body(), headers=hdr())
    assert r.status_code == 599 and r.json()["error"]["type"] == "network_down"
    assert "network_down" in r.json()["error"]["message"]
    assert len(up.calls) == 4                                        # 1 try + at most 3 retries
    assert len([d for d in sleeps if d >= 1]) == 3                   # backoff between the 4 tries
    assert c.get("/admin/stats").json()["upstream_calls_today"] == 0  # nothing got an HTTP response
    rec = log_lines(s)[0]
    assert rec["connection_errors"] == 4 and rec["upstream_http_responses"] == 0


def test_after_network_down_next_calls_fail_fast_without_trying(tmp_path):
    up = Upstream(statuses=[CONN] * 4)
    c, _, _ = make(tmp_path, up)
    c.post("/v1/chat/completions", json=body(), headers=hdr())
    n = len(up.calls)
    r = c.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": "other"}]), headers=hdr())
    assert r.status_code == 599 and r.json()["error"]["type"] == "network_down" and len(up.calls) == n


def test_connection_error_then_recovery_counts_only_the_http_response(tmp_path):
    up = Upstream(statuses=[CONN, CONN])
    c, _, _ = make(tmp_path, up)
    r = c.post("/v1/chat/completions", json=body(), headers=hdr())
    assert r.status_code == 200 and len(up.calls) == 3
    assert c.get("/admin/stats").json()["upstream_calls_today"] == 1


def test_googles_429_counts_and_proxy_refusal_does_not_and_marker_differs(tmp_path):
    up = Upstream(statuses=[429] * 6)
    c, _, _ = make(tmp_path, up, rpd=100)
    r = c.post("/v1/chat/completions", json=body(), headers=hdr())
    assert r.status_code == 429 and r.json()["error"]["message"] == "e429"      # Google's 429, passed through
    assert "type" not in r.json()["error"]
    assert c.get("/admin/stats").json()["upstream_calls_today"] == 6            # each got an HTTP response
    c2, _, _ = make(tmp_path / "b", Upstream(), rpd=1)
    assert c2.post("/v1/chat/completions", json=body(), headers=hdr()).status_code == 200
    r2 = c2.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": "z"}]), headers=hdr())
    assert r2.status_code == 429 and r2.json()["error"]["type"] == "proxy_daily_limit"
    assert "proxy_daily_limit" in r2.json()["error"]["message"]
    for _ in range(3):
        c2.post("/v1/chat/completions", json=body(messages=[{"role": "user", "content": "z"}]), headers=hdr())
    assert c2.get("/admin/stats").json()["upstream_calls_today"] == 1          # refusals never count


def test_daily_counter_check_does_not_count(tmp_path):
    ctr = DailyCounter(tmp_path / "c.json", 2)
    ctr.check("m"); ctr.check("m")
    assert ctr.count("m") == 0
    ctr.record("m"); ctr.record("m")
    with pytest.raises(Exception):
        ctr.check("m")


def test_switching_back_to_a_key_used_earlier_today_restores_its_count(tmp_path):
    path = tmp_path / "c.json"
    day = lambda: "2026-12-02"
    a = DailyCounter(path, 480, today=day, scope="aaaa1111")
    for _ in range(300):
        a.record("m")
    b = DailyCounter(path, 480, today=day, scope="bbbb2222")           # switch to key b: fresh
    assert b.count("m") == 0
    for _ in range(5):
        b.record("m")
    a2 = DailyCounter(path, 480, today=day, scope="aaaa1111")          # back to key a: its 300 are restored, not 0
    assert a2.count("m") == 300
    a2.record("m")
    b2 = DailyCounter(path, 480, today=day, scope="bbbb2222")
    assert b2.count("m") == 5
    assert DailyCounter(path, 480, today=day, scope="aaaa1111").count("m") == 301


def test_restore_honours_corrected_to_and_never_crosses_days(tmp_path):
    path = tmp_path / "c.json"
    hist = tmp_path / "daily_counter_history.jsonl"
    hist.write_text(json.dumps({"date": "2026-12-02", "counts": {"m": 480}, "scope": "kkkk", "corrected_to": {"m": 108}}) + "\n")
    path.write_text(json.dumps({"date": "2026-12-02", "counts": {"m": 7}, "scope": "other"}))
    assert DailyCounter(path, 480, today=lambda: "2026-12-02", scope="kkkk").count("m") == 108
    path.write_text(json.dumps({"date": "2026-12-03", "counts": {"m": 7}, "scope": "other"}))
    assert DailyCounter(path, 480, today=lambda: "2026-12-03", scope="kkkk").count("m") == 0


def test_quota_day_is_the_pacific_calendar_day():
    from infra.llm_proxy.app import quota_day
    import re
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", quota_day())
