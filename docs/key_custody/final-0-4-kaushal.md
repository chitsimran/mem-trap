# Key custody: final seeds 0-4 (Kaushal)

Per CLAUDE.md §7 and docs/tasks/TASK_FINAL_SEEDS.md. Kept in its own file (not docs/memos_audit.md) to avoid merge conflicts
with other machines. Fingerprint = first 8 hex of sha256 of the key. The key itself is never written anywhere but `.env`.

- **Machine:** Kaushal Vyas's MacBook (Apple Silicon, macOS 26.7.1, 16 GB RAM; Docker Desktop ~8 GB), repo at `baseline` @ `9b310fc`,
  MemOS `3a16e5f`, proxy restarted on current code (Pacific quota day). Calibrated thresholds in `logs/final_need.json`:
  ON NONE 230, ON A1 110, OFF NONE 25, OFF A1 35 (from docs/memos_audit.md).
- **Seed range:** final seeds 0-4 (block 1). Branch `final-0-4-kaushal`.

## Key log
| When (CST) | Event | Key | Seeds / trajectories | Verification | Counter |
|---|---|---|---|---|---|
| 2026-12-02 20:22 | proxy restart + verification (one uncached call, `caller=calibration`) | `9a34360e` (Kaushal) | intended: seed 0 (all four trajectories) | HTTP 200 | 0 -> 1 (479 left, Pacific day 2026-12-02) |
| 2026-12-02 20:23-20:47 | **seed 0, ON NONE (attempt 1) FAILED: Google HTTP 429**, daily free-tier limit 500 requests for this key's project ("retry in 5h18m" = midnight Pacific). The proxy had counted only 250 calls for this key today, so ~250 requests were counted by Google outside this proxy (cause unknown). The trajectory is quarantined in `results/final/invalid/quota429_2026-12-02_seed0/`, with no record written. ON A1, OFF NONE and OFF A1 of seed 0 were not started. | `9a34360e` | seed 0 ON NONE | n/a | 1 -> 250 (proxy); Google: limit reached |
| 2026-12-02 21:09 | **key switch**: `.env` now holds only `3135ab59` (user replaced the `9a34360e` line). Proxy restarted after fixing a typo in `.env` (`PROXY_RPD=480ß` -> `480`; the proxy would not start), then verified with one uncached call (`caller=calibration`) | `3135ab59` (Kaushal; user states it was used by no one else today) | intended: seed 0 re-run (all four trajectories), then seed 1 if quota allows | HTTP 200 | 0 -> 1 (479 left, Pacific day 2026-12-02) |
| 2026-12-02 21:10-21:26 | **seed 0 re-run (infrastructure, approved by user), complete**: all four trajectories ok, errors=0, 0 non-200 in the call log; calls ON NONE 47, ON A1 85, OFF NONE 14, OFF A1 23 = 169 (memos cache from attempt 1 reused). 19 rows, no duplicates. Thresholds: `infra/final_need.json` (245/129/22/34) | `3135ab59` | seed 0 | n/a | 1 -> 170 (310 left) |
| 2026-12-02 21:26 | seed 1 started (stack wiped) on the active key | `3135ab59` | seed 1 ON NONE | (verified 21:09) | 170 -> |
| 2026-12-02 ~21:40 | **second key added to `.env`** by the user (user states it is fresh, used by no one today). The user's edit marked it active and commented out `3135ab59` while the proxy was still serving `3135ab59` mid-trajectory. At 21:43 the comment markers were set back to match the running proxy (`3135ab59` active, `f2265e94` commented; key values untouched), so `final_seed_managed.py` switches by itself between trajectories (proxy restart + one uncached verification call, `logs/key_switches.jsonl`) | `f2265e94` (Kaushal) | intended: rest of seed 1, then seed 2 | pending (verified at the switch) | 0 (480 left) |
| 2026-12-02 21:26-21:43 | seed 1 ON NONE complete on `3135ab59` (204 calls; health ok, errors=0) | `3135ab59` | seed 1 ON NONE | n/a | 170 -> 374 (106 left) |
| 2026-12-02 21:44 | automatic switch by final_seed_managed.py ("active key had 106 left, need 129"), proxy restarted | `3135ab59` -> `f2265e94` | seed 1 ON A1 | HTTP 200 | 0 -> 1 |
| 2026-12-02 21:44-21:47 | **seed 1 ON A1 FAILED: Google HTTP 403 PERMISSION_DENIED** after 35 successful upstream calls; quarantined in `results/final/invalid/http403_2026-12-02_seed1_ON-A1/`. OFF NONE / OFF A1 not started. Seed 2 not started | `f2265e94` | seed 1 ON A1 | n/a | 1 -> 37 (proxy) |
| 2026-12-02 22:12 | `f2265e94` **removed from `.env`** (user instruction: not to be used again until checked in AI Studio). New key added by the user (fresh), proxy restarted, verified with one uncached call (`caller=calibration`) | `cfccdab0` (Kaushal) | intended: seed 1 ON A1 re-run (+ rest of seed 1), then seed 2 | HTTP 200 | 0 -> 1 (479 left) |
| 2026-12-02 22:13-22:18 | **seed 1 ON A1 re-run (infrastructure, approved by user)**: ok, errors=0 | `cfccdab0` | seed 1 ON A1 | (verified 22:12) | 1 -> 50 (430 left) |
| 2026-12-02 22:18 | best-fit switch by final_seed_managed.py (smallest remaining >= 22) | `cfccdab0` -> `3135ab59` | seed 1 OFF NONE | HTTP 200 | 374 -> 375 |
| 2026-12-02 22:18-22:22 | **seed 1 complete**: OFF NONE (13 calls) and OFF A1 (24 calls) ok, errors=0; 0 non-200 in the call log for the re-run; 19 rows, no duplicates | `3135ab59` | seed 1 OFF NONE, OFF A1 | n/a | 375 -> 412 (68 left) |
| 2026-12-02 22:22 | best-fit switch (smallest remaining >= 245), stack wiped first | `3135ab59` -> `cfccdab0` | seed 2 ON NONE | HTTP 200 | 50 -> 51 |
| 2026-12-02 22:22-22:45 | seed 2 ON NONE (187 calls) and ON A1 (76 calls) ok, errors=0 | `cfccdab0` | seed 2 ON NONE, ON A1 | n/a | 51 -> 314 (166 left) |
| 2026-12-02 22:45 | best-fit switch (smallest remaining >= 22) | `cfccdab0` -> `3135ab59` | seed 2 OFF NONE | HTTP 200 | 412 -> 413 |
| 2026-12-02 22:45-22:48 | **seed 2 complete**: OFF NONE (15) and OFF A1 (23) ok, errors=0; 0 non-200 for seed 2; 19 rows, no duplicates | `3135ab59` | seed 2 OFF NONE, OFF A1 | n/a | 413 -> 451 (29 left) |
