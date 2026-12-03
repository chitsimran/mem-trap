# Quarantined: final seed 1, trajectory ON A1 (attempt 1), 2026-12-02 21:44-21:47 CST

Infrastructure failure, not an outcome-based exclusion. Key `f2265e94` (switched in by final_seed_managed.py between ON NONE and
ON A1, verification call HTTP 200) served 35 upstream calls in this trajectory (memos 10, judge 4, agent 21; plus 125 memos cache
hits), then Google returned HTTP 403 PERMISSION_DENIED "The caller does not have permission" on a judge call. Cause unknown from here
(key restricted/revoked, or project-level block). The runner recorded nothing for this trajectory; its orphan snapshots (k=0, k=1)
and records.errors.jsonl are here. Seed 1's ON NONE finished on key `3135ab59` and IS recorded (3 rows); OFF NONE and OFF A1 were
not started. Seed 1 counts as STARTED 2026-12-02 21:26 CST.
