"""Host-side handle on the in-process MemOS worker (infra/memos/lib_worker.py), run inside the
memos container with `docker exec -i`. Same call shapes as MemOSClient so the runner can use either."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .memos_client import Cube, MemOSError

WORKER = Path(__file__).resolve().parents[1] / "infra" / "memos" / "lib_worker.py"
RESULT = "@@RESULT@@ "


class LibMemOS:
    def __init__(self, condition: str, container: str = "memos-api-docker", startup_timeout: int = 300, env: dict[str, str] | None = None):
        assert condition in ("ON", "OFF")
        self.condition, self.container = condition, container
        self.proc: subprocess.Popen | None = None
        self.startup_timeout = startup_timeout
        self.extra_log: list[str] = []
        self.env = env or {}          # per-worker env overrides, e.g. MEMRADER_MODEL for the drift comparison

    def start(self) -> dict[str, Any]:
        self.proc = subprocess.Popen(["docker", "exec", "-i", *[x for k, v in self.env.items() for x in ("-e", f"{k}={v}")], self.container, "python", "-u", "-c", WORKER.read_text()],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        ready = self._read()
        if not ready.get("ready"):
            raise MemOSError(f"worker did not start: {ready}")
        return self.call("init", condition=self.condition)

    def _read(self) -> dict[str, Any]:
        assert self.proc and self.proc.stdout
        while True:
            line = self.proc.stdout.readline()
            if line == "":
                raise MemOSError(f"worker exited (rc={self.proc.poll()}); recent output:\n" + "\n".join(self.extra_log[-30:]))
            if line.startswith(RESULT):
                return json.loads(line[len(RESULT):])
            self.extra_log.append(line.rstrip())

    def call(self, op: str, **kw: Any) -> dict[str, Any]:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(json.dumps({"op": op, **kw}) + "\n")
        self.proc.stdin.flush()
        r = self._read()
        if not r.get("ok"):
            raise MemOSError(f"{op} failed: {r.get('error')}\n{r.get('trace')}")
        return r["result"]

    # --- MemOSClient-compatible surface -------------------------------------------------------
    def add(self, cube: Cube, messages: list[dict[str, str]], mode: str) -> dict[str, Any]:
        return self.call("add", cube=cube.cube_id, messages=messages, mode=mode)

    def search(self, cube: Cube, query: str, top_k: int = 5, relativity: float | None = None) -> dict[str, Any]:
        return self.call("search", cube=cube.cube_id, query=query, top_k=top_k, relativity=relativity)

    def round(self, cube: Cube) -> dict[str, Any]:
        return self.call("round", cube=cube.cube_id)

    def info(self) -> dict[str, Any]:
        return self.call("info")

    def close(self) -> None:
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=20)
            except Exception:
                self.proc.kill()
