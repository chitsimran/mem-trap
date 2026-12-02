"""Offline integrity audit: for every result file marked valid, scan the proxy log for ANY non-200 call
stamped with that trial's run_id (MemOS-caller calls separately). Makes no LLM calls.

  uv run python -m memtrap.experiments.integrity_audit
"""
from __future__ import annotations

import collections
import glob
import json
from pathlib import Path

from ..config import get_settings


def run_id_of(path: str) -> str | None:
    d = json.loads(Path(path).read_text())
    return d.get("run_id") if isinstance(d, dict) else None


def main() -> None:
    s = get_settings()
    rows = [json.loads(l) for l in s.llm_log_path.read_text().splitlines()]
    by_run: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        by_run[r.get("run_id") or ""].append(r)
    files = sorted(glob.glob(str(s.results_dir / "b1_audit" / "*.json")))
    out, findings = [], []
    for f in files:
        name = Path(f).name
        if name.startswith(("search_", "analysis_", "ltm_rates", "integrity_", "lang_embedding", "lib_libB1.json", "drift-")):
            continue
        try:
            d = json.loads(Path(f).read_text())
        except ValueError:
            continue
        rid = d.get("run_id") if isinstance(d, dict) else None
        if not rid:
            continue
        calls = by_run.get(rid, [])
        bad = [c for c in calls if c.get("status") != 200]
        bad_memos = [c for c in bad if c.get("caller") == "memos"]
        rec = {"file": name, "run_id": rid, "proxy_entries": len(calls), "non200": len(bad), "non200_memos_caller": len(bad_memos),
               "non200_detail": [{"id": c["id"], "caller": c["caller"], "model": c["model"], "status": c["status"]} for c in bad[:5]]}
        out.append(rec)
        if bad:
            findings.append(rec)
    # libB1 is one report file covering run ids libB1-A1 / libB1-NONE
    for rid in ("libB1-A1", "libB1-NONE"):
        calls = by_run.get(rid, [])
        bad = [c for c in calls if c.get("status") != 200]
        rec = {"file": f"lib_libB1.json ({rid})", "run_id": rid, "proxy_entries": len(calls), "non200": len(bad),
               "non200_memos_caller": sum(c["caller"] == "memos" for c in bad),
               "non200_detail": [{"id": c["id"], "caller": c["caller"], "model": c["model"], "status": c["status"]} for c in bad[:5]]}
        out.append(rec)
        if bad:
            findings.append(rec)
    (s.results_dir / "b1_audit" / "integrity_audit.json").write_text(json.dumps({"checked": out, "with_non200": findings}, indent=1))
    print(f"{'file':<34}{'run_id':<16}{'entries':>8}{'non-200':>9}{'memos non-200':>15}")
    for r in out:
        print(f"{r['file']:<34}{r['run_id']:<16}{r['proxy_entries']:>8}{r['non200']:>9}{r['non200_memos_caller']:>15}")
    print("\nruns with ANY non-200:", [(r["run_id"], r["non200"], r["non200_detail"]) for r in findings])


if __name__ == "__main__":
    main()
