"""Library-mode consolidation round (B1 candidate (a)). Runs INSIDE the memos container against the
same Neo4j/Qdrant/LLM-proxy/embedder config as the server, using MemOS's own Python API; MemOS source
is not modified. Usage (stdin, so nothing is written into the MemOS checkout):

  docker exec -i memos-api-docker python - <cube_id> [scope ...] < infra/memos/library_round.py

The server itself runs with MOS_ENABLE_REORGANIZE=false, so no timer thread and no add-time resolver
are active; this script explicitly calls GraphStructureReorganizer.optimize_structure(scope, user_name=cube).
Prints one JSON object with candidate counts and wall time."""
import json
import os
import sys
import time

from memos.api.handlers.component_init import init_server

cube = sys.argv[1]
scopes = sys.argv[2:] or ["LongTermMemory", "UserMemory"]
comps = init_server()
mm = comps["memory_manager"]
reorg = mm.reorganizer
# optimize_structure reads this flag, which the constructor only creates when is_reorganize=True
# (that mode would also start the uncontrollable timer thread). Instance state only, no source change.
if not hasattr(reorg, "_is_optimizing"):
    reorg._is_optimizing = {"LongTermMemory": False, "UserMemory": False}
g = comps["graph_db"]
out = {"cube": cube, "is_reorganize_flag": bool(reorg.is_reorganize), "scopes": {}}
for scope in scopes:
    cands = g.get_structure_optimization_candidates(scope, user_name=cube)
    t0 = time.time()
    reorg.optimize_structure(scope=scope, user_name=cube)
    out["scopes"][scope] = {"candidates_before": len(cands), "seconds": round(time.time() - t0, 1)}
print("LIBRARY_ROUND_RESULT " + json.dumps(out), flush=True)
sys.stdout.flush()
os._exit(0)
