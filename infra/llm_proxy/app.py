"""OpenAI-compatible logging / caching / rate-limiting proxy (CLAUDE.md §7).

Every LLM call in the project goes through here. The caller tag is the incoming
bearer token (memos | agent | judge | calibration); it is logged and NEVER
forwarded. The real provider key exists only in this process's environment.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
OLLAMA_BASE = "http://localhost:11434/v1"

# Parameters forwarded upstream. Everything else is stripped and logged.
ALLOWED_PARAMS = frozenset({
    "model", "messages", "temperature", "top_p", "max_tokens",
    "max_completion_tokens", "n", "stop", "tools", "tool_choice",
    "response_format",
})
# Parameters we handle ourselves and never forward.
LOCAL_PARAMS = frozenset({"stream"})
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_TRIES = 6
MAX_CONN_RETRIES = 3        # connection/DNS errors: at most 3 retries, then fail fast ("network down")
NET_DOWN_HOLD_S = 15.0      # after giving up, refuse upstream calls immediately for this long
LIMIT_MARKER = "proxy_daily_limit"      # proxy-generated 429s carry this type, so they are never confused with Google's 429
NET_MARKER = "network_down"


@dataclass
class ProxySettings:
    gemini_api_key: str = ""
    rpm: float = 12.0
    rpd: int = 480
    bucket_capacity: float = 1.0
    gemini_base: str = GEMINI_BASE
    ollama_base: str = OLLAMA_BASE
    cache_dir: Path = Path(".cache/llm")
    log_path: Path = Path("logs/llm_calls.jsonl")
    counter_path: Path = Path("logs/daily_counter.json")
    models: tuple[str, ...] = ("gemini-3.5-flash-lite",)
    force_temp_zero_callers: frozenset[str] = frozenset({"memos"})
    backoff_base: float = 2.0
    backoff_cap: float = 60.0


def quota_day() -> str:
    """The quota day is the Pacific-time calendar day (Google's free-tier quotas reset at midnight Pacific)."""
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


class DailyLimitExceeded(Exception):
    pass


class TokenBucket:
    """Global token bucket; FIFO because the lock is held while waiting."""

    def __init__(self, rpm: float, capacity: float = 1.0,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.rate = rpm / 60.0
        self.capacity = capacity
        self.tokens = capacity
        self.clock, self.sleep = clock, sleep
        self.last = clock()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self.clock()
                self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
                self.last = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                await self.sleep((1.0 - self.tokens) / self.rate)


class DailyCounter:
    """Counts UPSTREAM attempts per local calendar day AND PER MODEL, persisted to disk. Free-tier quotas
    are per model (a 429 storm on one model, e.g. gemini-3.8-flash's 20/day, must not eat another model's
    budget), so the limit applies to each model separately. Only requests that got an upstream HTTP response
    (any status from Google) count: connection/DNS errors and the proxy's own refusals do not."""

    def __init__(self, path: Path, limit: int, today: Callable[[], str] = lambda: quota_day(), scope: str = ""):
        # `scope` = a short fingerprint of the API key: quotas belong to a key/project, so a different key starts a fresh count.
        self.path, self.limit, self.today, self.scope = path, limit, today, scope

    def _read(self) -> dict[str, Any]:
        try:
            d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            d = {}
        if d.get("date") != self.today() or "counts" not in d or d.get("scope", "") != self.scope:
            if d.get("counts") and d.get("date") == self.today():       # key changed today: keep the old key's counts on record
                with self.path.with_name("daily_counter_history.jsonl").open("a") as f:
                    f.write(json.dumps({**d, "retired_for_scope": self.scope}) + "\n")
                d = {"date": self.today(), "counts": self._restored_counts(), "scope": self.scope}
                self.path.write_text(json.dumps(d))                     # persist now, so reads never retire the same record twice
            else:
                d = {"date": self.today(), "counts": {}, "scope": self.scope}
                if d["counts"] == {} and self.scope:
                    d["counts"] = self._restored_counts()
        return d

    def _restored_counts(self) -> dict[str, int]:
        """Switching back to a key already used today: take its latest retired record from the history file
        (a later record of the same key and day wins; `corrected_to` is honored only on the record that carries it)."""
        hist = self.path.with_name("daily_counter_history.jsonl")
        best: dict[str, Any] | None = None
        try:
            for line in hist.read_text().splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("date") == self.today() and r.get("scope", "") == self.scope and r.get("counts"):
                    best = r
        except OSError:
            return {}
        if not best:
            return {}
        return dict(best.get("corrected_to") or best["counts"])

    def by_model(self) -> dict[str, int]:
        return dict(self._read()["counts"])

    def count(self, model: str | None = None) -> int:
        c = self._read()["counts"]
        return int(c.get(model, 0)) if model else int(sum(c.values()))

    def check(self, model: str = "default") -> None:
        """Raise DailyLimitExceeded if the model is at its limit. Does not count anything."""
        d = self._read()
        n = d["counts"].get(model, 0)
        if n >= self.limit:
            raise DailyLimitExceeded(
                f"{LIMIT_MARKER}: daily proxy limit reached for model {model} ({n}/{self.limit} upstream HTTP responses on {d['date']}). "
                "This is the proxy's own limit, not Google's. Raise PROXY_RPD only if your AI Studio quota for that model allows it.")

    def increment(self, model: str = "default") -> int:
        """check(), then count one upstream HTTP response."""
        self.check(model)
        return self.record(model)

    def record(self, model: str = "default") -> int:
        """Count one upstream HTTP response (unconditionally)."""
        d = self._read()
        n = d["counts"].get(model, 0)
        d["counts"][model] = n + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d))
        return n + 1


def cache_key(req: dict[str, Any], salt: str) -> str:
    keyed = {k: req.get(k) for k in
             ("model", "messages", "temperature", "tools", "tool_choice", "response_format", "max_tokens")}
    keyed["salt"] = salt
    return hashlib.sha256(json.dumps(keyed, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sanitize(req: dict[str, Any], caller: str, force_zero: frozenset[str]) -> tuple[dict, list[str], dict]:
    """Return (request to forward, stripped param names, forced params)."""
    stripped = sorted(k for k in req if k not in ALLOWED_PARAMS and k not in LOCAL_PARAMS)
    out = {k: v for k, v in req.items() if k in ALLOWED_PARAMS}
    forced: dict[str, Any] = {}
    if caller in force_zero and out.get("temperature") != 0:
        out["temperature"] = 0
        forced["temperature"] = 0
    return out, stripped, forced


def to_sse(resp: dict[str, Any]):
    """Convert a non-streaming chat completion into an SSE stream."""
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    base = {"id": resp.get("id", "chatcmpl-proxy"), "object": "chat.completion.chunk",
            "created": resp.get("created", int(time.time())), "model": resp.get("model", "")}
    delta: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
    if msg.get("tool_calls"):
        delta["tool_calls"] = [{"index": i, **tc} for i, tc in enumerate(msg["tool_calls"])]
    first = {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
    last = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": choice.get("finish_reason") or "stop"}]}
    if resp.get("usage"):
        last["usage"] = resp["usage"]

    def gen():
        yield f"data: {json.dumps(first)}\n\n"
        yield f"data: {json.dumps(last)}\n\n"
        yield "data: [DONE]\n\n"
    return gen()


@dataclass
class ProxyState:
    settings: ProxySettings
    client: httpx.AsyncClient
    bucket: TokenBucket
    counter: DailyCounter
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    run_id: str = ""
    clock: Callable[[], float] = time.monotonic
    net_down_until: float = 0.0
    log_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def create_app(settings: ProxySettings | None = None, *,
               transport: httpx.AsyncBaseTransport | None = None,
               clock: Callable[[], float] = time.monotonic,
               sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
               today: Callable[[], str] = lambda: quota_day()) -> FastAPI:
    s = settings or ProxySettings()
    state = ProxyState(
        settings=s,
        client=httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(180.0)),
        bucket=TokenBucket(s.rpm, s.bucket_capacity, clock, sleep),
        counter=DailyCounter(s.counter_path, s.rpd, today, scope=hashlib.sha256(s.gemini_api_key.encode()).hexdigest()[:8] if s.gemini_api_key else ""),
        sleep=sleep,
        clock=clock,
    )
    app = FastAPI(title="memtrap llm proxy")
    app.state.proxy = state

    async def write_log(rec: dict[str, Any]) -> None:
        async with state.log_lock:
            s.log_path.parent.mkdir(parents=True, exist_ok=True)
            with s.log_path.open("a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    async def call_upstream(model: str, body: dict[str, Any]) -> tuple[int, dict[str, Any], int, dict[str, int]]:
        """Returns (status, json body, attempts, {"http": n, "conn_errors": n}). Retries 429/5xx with backoff + jitter;
        connection errors are retried at most MAX_CONN_RETRIES times, then fail fast as 599 `network_down`.
        Only attempts that got an upstream HTTP response are counted against the daily limit."""
        local = model.startswith("ollama/")
        if local:
            url, headers = s.ollama_base + "/chat/completions", {}
            body = {**body, "model": model[len("ollama/"):]}
        else:
            url = s.gemini_base + "/chat/completions"
            headers = {"Authorization": f"Bearer {s.gemini_api_key}"}
        stats = {"http": 0, "conn_errors": 0}
        if not local and state.clock() < state.net_down_until:
            return 599, {"error": {"type": NET_MARKER, "message": f"{NET_MARKER}: upstream unreachable a moment ago; failing fast"}}, 0, stats
        status, data = 0, {}
        for attempt in range(1, MAX_TRIES + 1):
            if not local:  # local model has no quota
                state.counter.check(model)  # may raise DailyLimitExceeded (not counted)
                await state.bucket.acquire()
            conn_error = False
            try:
                r = await state.client.post(url, json=body, headers=headers)
                status = r.status_code
                if not local:
                    state.counter.record(model)     # got an HTTP response from Google: counts
                stats["http"] += 1
                try:
                    data = r.json()
                except ValueError:
                    data = {"error": {"message": r.text[:500]}}
                if isinstance(data, list):  # Gemini sometimes wraps errors in a list
                    data = data[0] if data else {}
            except httpx.HTTPError as e:
                conn_error = True
                stats["conn_errors"] += 1
                status, data = 599, {"error": {"type": NET_MARKER, "message": f"transport error: {e!r}"}}
            if conn_error and stats["conn_errors"] > MAX_CONN_RETRIES:
                data = {"error": {"type": NET_MARKER, "message": f"{NET_MARKER}: no connection to the upstream after "
                                  f"{MAX_CONN_RETRIES} retries ({data['error']['message']})"}}
                state.net_down_until = state.clock() + NET_DOWN_HOLD_S
                return 599, data, attempt, stats
            if status not in RETRY_STATUS and not conn_error:
                return status, data, attempt, stats
            if attempt < MAX_TRIES:
                delay = min(s.backoff_cap, s.backoff_base * 2 ** (attempt - 1)) + random.uniform(0, 1)
                await state.sleep(delay)
        return status, data, MAX_TRIES, stats

    @app.get("/health")
    async def health() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "proxy"} for m in s.models]}

    @app.post("/admin/run_id")
    async def set_run_id(request: Request) -> dict[str, str]:
        state.run_id = str((await request.json()).get("run_id", ""))
        return {"run_id": state.run_id}

    @app.get("/admin/stats")
    async def stats() -> dict[str, Any]:
        return {"date": state.counter.today(), "upstream_calls_today": state.counter.count(),
                "by_model": state.counter.by_model(), "rpd_limit_per_model": s.rpd, "rpm": s.rpm, "run_id": state.run_id}

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        t0 = time.monotonic()
        auth = request.headers.get("authorization", "")
        caller = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        caller = caller or "unknown"
        try:
            raw = await request.json()
            assert isinstance(raw, dict) and "model" in raw and "messages" in raw
        except Exception:
            return JSONResponse({"error": {"message": "body must be JSON with model and messages"}}, status_code=400)
        want_stream = bool(raw.get("stream"))
        salt = request.headers.get("x-cache-salt", "")
        run_id = request.headers.get("x-run-id") or state.run_id
        req, stripped, forced = sanitize(raw, caller, s.force_temp_zero_callers)
        key = cache_key(req, salt)
        cpath = s.cache_dir / f"{key}.json"

        rec: dict[str, Any] = {
            "id": uuid.uuid4().hex[:16], "ts": time.time(), "caller": caller, "model": req["model"],
            "request": req, "stripped_params": stripped, "forced_params": forced,
            "cache_salt": salt, "run_id": run_id, "cache_hit": False, "attempts": 0,
        }
        if not s.gemini_api_key and not req["model"].startswith("ollama/") and not cpath.exists():
            rec.update(status=500, response={"error": {"message": "proxy has no GEMINI_API_KEY"}},
                       latency_ms=0)
            await write_log(rec)
            return JSONResponse(rec["response"], status_code=500)

        if cpath.exists():
            data, status = json.loads(cpath.read_text()), 200
            rec["cache_hit"] = True
        else:
            try:
                status, data, attempts, ustats = await call_upstream(req["model"], req)
            except DailyLimitExceeded as e:
                rec.update(status=429, response={"error": {"message": str(e), "type": LIMIT_MARKER}},
                           latency_ms=int((time.monotonic() - t0) * 1000))
                await write_log(rec)
                return JSONResponse(rec["response"], status_code=429)
            rec["attempts"] = attempts
            rec["upstream_http_responses"], rec["connection_errors"] = ustats["http"], ustats["conn_errors"]
            if status == 200:
                s.cache_dir.mkdir(parents=True, exist_ok=True)
                cpath.write_text(json.dumps(data))
        rec.update(status=status, response=data, latency_ms=int((time.monotonic() - t0) * 1000))
        await write_log(rec)
        if status != 200:
            return JSONResponse(data, status_code=status)
        if want_stream:
            return StreamingResponse(to_sse(data), media_type="text/event-stream")
        return JSONResponse(data)

    return app
