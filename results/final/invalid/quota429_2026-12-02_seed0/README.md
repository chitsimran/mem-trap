# Quarantined: final seed 0, trajectory ON NONE (attempt 1), 2026-12-02 20:23-20:47 CST

Infrastructure failure, not an outcome-based exclusion. Google returned HTTP 429 RESOURCE_EXHAUSTED for key `9a34360e`:
"Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 500,
model: gemini-3.5-flash-lite ... requests per day limit exceeded on Free Tier ... Please retry in 5h18m" (= midnight Pacific).
The proxy had counted only 250 upstream calls for this key on Pacific day 2026-12-02 (1 verification + 249 in this trajectory:
memos 151 + 3x429, judge 14 + 1x429, agent 12, all non-cached), so ~250 requests on Google's side were not made through this proxy
(cause unknown: the same key/project used elsewhere today, or Google counting differently). The runner recorded nothing for this
trajectory (no row in records.jsonl); its orphan snapshots (k=0,1,3) and records.errors.jsonl are here. The other three trajectories
of seed 0 were never started. Seed 0 counts as STARTED 2026-12-02 20:23 CST (before the D3 deadline).
