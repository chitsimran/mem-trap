"""B1 read-only analysis of the existing Neo4j state and round files: cross-cube links, PARENT/INFERS
direction and depth, per-pass candidate counts (ran vs skipped), and whether summary nodes are ever
candidates again. Makes NO LLM calls."""
from __future__ import annotations

import collections
import glob
import json

from neo4j import GraphDatabase

from ..config import get_settings

MIN_GROUP = 20


def main() -> None:
    s = get_settings()
    out = s.results_dir / "b1_audit"
    d = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_user, s.neo4j_password))
    res: dict = {}
    with d.session(database=s.neo4j_db) as q:
        res["nodes_per_cube"] = {r["u"]: r["n"] for r in q.run("MATCH (n:Memory) RETURN n.user_name AS u, count(n) AS n")}
        res["relationship_types"] = {r["t"]: r["n"] for r in q.run("MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS n")}
        res["cross_cube_edges_by_type"] = {r["t"]: r["n"] for r in q.run(
            "MATCH (a)-[r]->(b) WHERE a.user_name <> b.user_name RETURN type(r) AS t, count(r) AS n")}
        res["parent_edges_per_cube"] = {r["u"]: r["n"] for r in q.run(
            "MATCH (a)-[r:PARENT]->(b) RETURN a.user_name AS u, count(r) AS n")}
        # direction: which end looks like the summary?
        rows = list(q.run("MATCH (a)-[:PARENT]->(b) RETURN a.id AS a, a.memory_type AS at, a.tags AS atags, a.key AS akey, "
                          "substring(a.memory,0,80) AS amem, b.memory_type AS bt, b.tags AS btags, substring(b.memory,0,80) AS bmem LIMIT 3"))
        res["parent_edge_samples"] = [dict(r) for r in rows]
        res["parent_source_tag_counts"] = {str(r["t"]): r["n"] for r in q.run(
            "MATCH (a)-[:PARENT]->() WITH DISTINCT a RETURN a.tags AS t, count(a) AS n")}
        res["parent_target_tag_counts"] = {str(r["t"]): r["n"] for r in q.run(
            "MATCH ()-[:PARENT]->(b) WITH DISTINCT b RETURN b.tags AS t, count(b) AS n")}
        # depth: a PARENT target that is itself a PARENT source (summary of a summary, or chained)
        res["parent_chain_edges (target is also a source)"] = q.run(
            "MATCH (a)-[:PARENT]->(b)-[:PARENT]->(c) RETURN count(*) AS n").single()["n"]
        res["summary_nodes_that_are_children_of_another_summary"] = q.run(
            "MATCH (x)-[:PARENT]->(s)-[:PARENT]->() RETURN count(DISTINCT s) AS n").single()["n"]
        # candidate query exactly as get_structure_optimization_candidates, per cube/scope, and whether it returns any PARENT-linked node
        cands = list(q.run("MATCH (n:Memory) WHERE n.status='activated' AND NOT ((n)-[:PARENT]->() OR ()-[:PARENT]->(n)) "
                           "RETURN n.user_name AS u, n.memory_type AS t, count(n) AS n"))
        res["candidates_now_per_cube_scope"] = [dict(r) for r in cands]
        res["candidates_that_have_parent_links"] = q.run(
            "MATCH (n:Memory) WHERE n.status='activated' AND NOT ((n)-[:PARENT]->() OR ()-[:PARENT]->(n)) AND "
            "((n)-[:PARENT]->() OR ()-[:PARENT]->(n)) RETURN count(n) AS n").single()["n"]
    d.close()
    rounds = {}
    for f in sorted(glob.glob(str(out / "b1r*-k*.json"))):
        r = json.load(open(f))
        rounds[r["run_id"]] = {"cube": r["cube"][-6:], "nodes_before": r["n_nodes_before_round"], "nodes_after": r["n_nodes"],
                               "PARENT_edges_after": r["edge_types"].get("PARENT", 0),
                               "scopes": {sc: {"candidates_before": v["candidates_before"],
                                               "ran": v["candidates_before"] >= MIN_GROUP and v["seconds"] > 0.0 or v["candidates_before"] >= MIN_GROUP,
                                               "seconds": v["seconds"]} for sc, v in r["library_result"]["scopes"].items()},
                               "new_summary_nodes": sum(1 for n in r["new_nodes_in_round"] if n["is_summary"]),
                               "memos_llm_calls": r["memos_llm_calls"]}
    res["rounds"] = rounds
    (out / "analysis_existing.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str)[:9000])


if __name__ == "__main__":
    main()
