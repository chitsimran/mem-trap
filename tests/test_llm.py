import json

import httpx
import pytest

from memtrap.config import Settings
from memtrap.llm import LLMError, chat

S = Settings(proxy_url="http://fake/v1", _env_file=None)


def fake(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_chat_sends_caller_tag_salt_runid_and_parses_text():
    seen = {}

    def h(req):
        seen["h"], seen["b"], seen["u"] = req.headers, json.loads(req.content), str(req.url)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                                                      "message": {"content": "OK"}}]})
    r = chat("agent", [{"role": "user", "content": "x"}], temperature=0.7, cache_salt="t1",
             run_id="R", settings=S, client=fake(h))
    assert r.text == "OK" and r.finish_reason == "stop"
    assert seen["u"] == "http://fake/v1/chat/completions"
    assert seen["h"]["authorization"] == "Bearer agent"
    assert seen["h"]["x-cache-salt"] == "t1" and seen["h"]["x-run-id"] == "R"
    assert seen["b"]["temperature"] == 0.7 and seen["b"]["model"] == S.gemini_model


def test_chat_returns_tool_calls():
    tc = [{"id": "1", "type": "function", "function": {"name": "escalate", "arguments": "{}"}}]

    def h(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": tc}}]})
    r = chat("agent", [], tools=[{"type": "function"}], settings=S, client=fake(h))
    assert r.tool_calls == tc and r.text == ""


def test_chat_raises_on_proxy_error():
    with pytest.raises(LLMError, match="429"):
        chat("judge", [], settings=S, client=fake(lambda r: httpx.Response(429, json={"error": "x"})))
