"""The ONLY way project code talks to an LLM: through the local proxy (CLAUDE.md §11.2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from .config import Settings, get_settings

Caller = Literal["agent", "judge", "memos", "calibration"]


class LLMError(RuntimeError):
    pass


@dataclass
class ChatResult:
    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # OpenAI format
    finish_reason: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


def chat(caller: Caller, messages: list[dict[str, Any]], *, tools: list[dict] | None = None,
         temperature: float = 0.0, cache_salt: str = "", run_id: str = "",
         response_format: dict | None = None, max_tokens: int | None = None,
         model: str | None = None, settings: Settings | None = None,
         client: httpx.Client | None = None) -> ChatResult:
    s = settings or get_settings()
    body: dict[str, Any] = {"model": model or s.gemini_model, "messages": messages,
                            "temperature": temperature}
    if tools:
        body["tools"] = tools
    if response_format:
        body["response_format"] = response_format
    if max_tokens:
        body["max_tokens"] = max_tokens
    headers = {"Authorization": f"Bearer {caller}", "X-Cache-Salt": cache_salt}
    if run_id:
        headers["X-Run-Id"] = run_id
    own = client is None
    c = client or httpx.Client(timeout=httpx.Timeout(600.0))
    try:
        r = c.post(f"{s.proxy_url}/chat/completions", json=body, headers=headers)
    finally:
        if own:
            c.close()
    if r.status_code != 200:
        raise LLMError(f"proxy returned {r.status_code}: {r.text[:300]}")
    data = r.json()
    choice = data["choices"][0]
    msg = choice.get("message", {})
    return ChatResult(text=msg.get("content") or "", tool_calls=msg.get("tool_calls") or [],
                      finish_reason=choice.get("finish_reason") or "", raw=data)
