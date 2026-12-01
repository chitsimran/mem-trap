"""Thin REST client for MemOS (/product/*). Request shapes are from BASELINE §4.5 and are
UNVERIFIED until B0/B1 confirm them against localhost:8000/docs (see docs/memos_audit.md)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from .config import Settings, get_settings

# Frozen in the audit (B1). Until then this is the best reading of the source.
SEARCH_EXTRA: dict[str, Any] = {"mode": "fast"}


class MemOSError(RuntimeError):
    pass


@dataclass(frozen=True)
class Cube:
    user_id: str
    cube_id: str


def new_cube() -> Cube:
    """A fresh user/cube per trial. NEVER reuse a cube across trials."""
    u = f"mt_{uuid.uuid4().hex[:16]}"
    return Cube(user_id=u, cube_id=u)


class MemOSClient:
    def __init__(self, settings: Settings | None = None, client: httpx.Client | None = None):
        self.s = settings or get_settings()
        self.http = client or httpx.Client(base_url=self.s.memos_url, timeout=httpx.Timeout(600.0))

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        r = self.http.post(path, json=payload)
        if r.status_code >= 300:
            raise MemOSError(f"{path} -> HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        if isinstance(data, dict) and data.get("code", 200) not in (200, 0):
            raise MemOSError(f"{path} -> code {data.get('code')}: {data.get('message')}")
        return data

    def add(self, cube: Cube, messages: list[dict[str, str]], mode: Literal["fast", "fine"]) -> dict[str, Any]:
        # async_mode="sync" is ALWAYS sent: `mode` only takes effect with it (CLAUDE.md §5.2).
        return self._post("/product/add", {
            "user_id": cube.user_id, "writable_cube_ids": [cube.cube_id],
            "async_mode": "sync", "mode": mode, "messages": messages})

    def search(self, cube: Cube, query: str, top_k: int | None = None, relativity: float | None = None) -> dict[str, Any]:
        # MemOS defaults except top_k (audit B1): mode fast, relativity 0.45, dedup mmr, rerank true.
        extra = {"relativity": relativity} if relativity is not None else {}
        return self._post("/product/search", {
            "user_id": cube.user_id, "readable_cube_ids": [cube.cube_id], "query": query,
            "top_k": top_k or self.s.top_k, **SEARCH_EXTRA, **extra})

    def get_all(self, cube: Cube) -> dict[str, Any]:
        return self._post("/product/get_all", {
            "user_id": cube.user_id, "memory_type": "text_mem", "mem_cube_ids": [cube.cube_id]})
