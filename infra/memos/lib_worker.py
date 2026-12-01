"""In-process ("library mode") MemOS worker. Runs INSIDE the memos container, which has MemOS's
dependencies, and talks to the same Neo4j / Qdrant / LLM proxy / embedder as the server, using MemOS's
OWN handlers (AddHandler, SearchHandler) and reorganizer. MemOS source and prompts are not modified.
The REST server is not used. Commands arrive as JSON lines on stdin; each result is one stdout line
prefixed with @@RESULT@@ (all other output is MemOS logging).

Condition semantics (CLAUDE.md §6, team decision 2026-12-01):
  OFF: reorganize=False; fast writes; nothing else runs.
  ON : reorganize=True so the add-time resolver runs (we start ONLY the message-consumer thread);
       the structure-optimizer loop is NEVER started. A pass happens only when we call `round`.
"""
import json
import logging
import sys
import threading
import time
import traceback

from memos.api.handlers.add_handler import AddHandler
from memos.api.handlers.base_handler import HandlerDependencies
from memos.api.handlers.component_init import init_server
from memos.api.handlers.search_handler import SearchHandler
from memos.api.product_models import APIADDRequest, APISearchRequest
from memos.context.context import ContextThread

RESULT = "@@RESULT@@ "
SCOPES = ("LongTermMemory", "UserMemory")


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.INFO)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(f"{record.name}: {record.getMessage()}"[:600])
        except Exception:
            pass

    def drain(self):
        out, self.lines = self.lines, []
        return out


cap = Capture()
logging.getLogger().addHandler(cap)
logging.getLogger().setLevel(logging.INFO)

comps = init_server()
deps = HandlerDependencies.from_init_server(comps)
add_handler, search_handler = AddHandler(deps), SearchHandler(deps)
mm = comps["memory_manager"]
reorg = mm.reorganizer
graph = comps["graph_db"]
state = {"condition": None}


def reply(obj):
    sys.stdout.write(RESULT + json.dumps(obj, default=str) + "\n")
    sys.stdout.flush()


def thread_report():
    ts = []
    for t in threading.enumerate():
        tgt = getattr(t, "_target", None)
        ts.append({"name": t.name, "target": getattr(tgt, "__name__", None), "alive": t.is_alive()})
    return {"threads": ts,
            "optimizer_loop_thread_running": any(x["target"] == "_run_structure_organizer_loop" for x in ts),
            # ContextThread hides its target, so identify the reorganizer's consumer through the handle we hold
            "consumer_thread_running": bool(getattr(reorg, "thread", None) and reorg.thread.is_alive()),
            "thread_names": sorted(x["name"] for x in ts),
            "has_structure_optimizer_thread_attr": hasattr(reorg, "structure_optimizer_thread"),
            "manager_is_reorganize": bool(mm.is_reorganize), "reorganizer_is_reorganize": bool(reorg.is_reorganize)}


def op_init(condition):
    state["condition"] = condition
    # optimize_structure reads this dict, which the constructor only creates when is_reorganize=True
    # (that mode would also start the unscoped optimizer loop, which we must not run).
    if not hasattr(reorg, "_is_optimizing"):
        reorg._is_optimizing = {"LongTermMemory": False, "UserMemory": False}
    reorg._reorganize_needed = False
    if condition == "ON":
        mm.is_reorganize = True
        reorg.is_reorganize = True
        if not (getattr(reorg, "thread", None) and reorg.thread.is_alive()):
            reorg.thread = ContextThread(target=reorg._run_message_consumer_loop)
            reorg.thread.start()
    return thread_report()


def drain_queue(timeout=900):
    t0 = time.time()
    while reorg.queue.unfinished_tasks and time.time() - t0 < timeout:
        time.sleep(0.5)
    return reorg.queue.unfinished_tasks


def op_add(cube, messages, mode):
    cap.drain()
    req = APIADDRequest(user_id=cube, writable_cube_ids=[cube], async_mode="sync", mode=mode, messages=messages)
    resp = add_handler.handle_add_memories(req)
    left = drain_queue() if state["condition"] == "ON" else 0
    return {"response": resp.model_dump(), "queue_unfinished": left, "log": cap.drain()}


def op_search(cube, query, top_k, relativity=None):
    kw = {"relativity": relativity} if relativity is not None else {}
    req = APISearchRequest(user_id=cube, readable_cube_ids=[cube], query=query, top_k=top_k, mode="fast", **kw)
    return search_handler.handle_search_memories(req).model_dump()


def op_round(cube):
    out = {"scopes": {}}
    for scope in SCOPES:
        cap.drain()
        cands = graph.get_structure_optimization_candidates(scope, user_name=cube)
        t0 = time.time()
        reorg.optimize_structure(scope=scope, user_name=cube)
        out["scopes"][scope] = {"candidates_before": len(cands), "seconds": round(time.time() - t0, 1), "log": cap.drain()}
    out["threads_after"] = thread_report()
    return out


OPS = {"init": op_init, "add": op_add, "search": op_search, "round": op_round, "info": lambda: thread_report()}
reply({"ready": True})
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        cmd = json.loads(line)
        op = cmd.pop("op")
        reply({"ok": True, "result": OPS[op](**cmd)})
    except Exception as e:
        reply({"ok": False, "error": repr(e), "trace": traceback.format_exc()[-3000:]})
