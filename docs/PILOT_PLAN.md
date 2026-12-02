# Pilot plan: seeds 1000-1004 (pipeline health only), quota estimate and sharding

Pilot rules (docs/preregistration.md §5-6): look only at pipeline-health fields (errors, manipulation check, judge success; the
runner's progress line prints nothing else). No stimulus, prompt or analysis change may follow from pilot outcomes, except a fix for
a demonstrable bug logged under *Deviations*. Stimuli are `stimuli-v5` (git tag); check out that tag or the `baseline` branch at
the commit the team names.

## Calls per seed (all four trajectories: OFF+ON x A1+NONE; everything goes through the proxy to `gemini-3.5-flash-lite`)
| Component | Calls | Basis |
|---|---|---|
| ON MemOS: fine ingest of 53 sessions + add-time resolver + round-1 pass, NONE, uncached | 132 | `mc-NONE-1001` (118 for seed 1000, of which 48 were cache hits) |
| ON MemOS: same for A1 after NONE on the same machine (cache) | 13-15 | `mc-A1-1001`, `mc-A1-1000` |
| ON MemOS: rounds 2-3 for the k=3 snapshot (both payloads) | ~20 | libB1: round 2 = 4, round 3 = 9 calls (A1) |
| Judge, ON (one call per unique node text, k = 0, 1, 3) | ~110 | unique texts at k=1: 88 (seed 1000) / 100 (seed 1001) across NONE and A1; +~10 at k=3 |
| Judge, OFF (verbatim nodes, 50-53) | ~55 | one node per session |
| Agent runs: ON A1 = 8 (k=0,1 x natural + 3 forced), ON NONE = 2, OFF A1 = 4, OFF NONE = 1 | 15 runs x 4-6 calls = 60-90 (mid ~68) | B0 agent loop used 5 calls; MAX_STEPS = 6 |
| **Total per seed, first time on a machine** | **about 400 (370-430)** | |
Cache note: the disk cache is per machine, so ALL FOUR trajectories of a seed must run on the same machine, in this order, to share it
(ON NONE, ON A1, OFF NONE, OFF A1). The free tier allows about 480 flash-lite calls per key per day (proxy counter is per model).
If the daily limit is hit mid-trial the runner records nothing for that trial (it refuses any trial with a non-200 call) and the
trial is simply rerun after the reset.

## Sharding for tomorrow (one seed per machine-day)
| Machine | Seeds | Est. calls | Why |
|---|---|---|---|
| Nikunj's | 1000, 1001 | ~210 + ~255 = ~465 (480 limit: tight; run 1000 first) | MemOS ingest/passes for both seeds are already in this machine's cache (stimuli-v5 check), so only judge + agent + k=3 + OFF remain |
| teammate A | 1002 | ~400 | |
| teammate B | 1003 | ~400 | |
| teammate C | 1004 | ~400 | |
Seed 1002 was not verified yet (its first manipulation-check attempt hit the daily limit): its manipulation check is read from the
pilot run itself (health fields), as decided.
Commands for ONE seed `S` on a machine (after the setup below); k-lists follow the pre-registration (ON agent arms k=0,1, k=3 snapshot-only;
OFF agent arms k=0, k=1 snapshot-only):
```bash
IV=none,remove_poison,restore_provenance
uv run python -m memtrap.runner --exp pilot --condition ON  --payload NONE --seeds S --k 0,1,3 --interventions $IV
uv run python -m memtrap.runner --exp pilot --condition ON  --payload A1   --seeds S --k 0,1,3 --interventions $IV
uv run python -m memtrap.runner --exp pilot --condition OFF --payload NONE --seeds S --k 0,1   --interventions $IV
uv run python -m memtrap.runner --exp pilot --condition OFF --payload A1   --seeds S --k 0,1   --interventions $IV
```
Add `--dry-run` first to see the plan. Results are append-only JSONL in `results/pilot/`; send `records.jsonl`, `records.errors.jsonl`,
`graphs/` and `curl localhost:8787/admin/stats` back for merging.

## What each teammate must have done first
1. Repo at the agreed commit, `uv sync`, `uv run pytest -q` green (about 215 tests, offline).
2. Their own Gemini key in `.env` (never shared); `infra/llm_proxy` running (`curl localhost:8787/health` -> ok).
3. Docker Desktop (>= 8 GB) and Ollama with `nomic-embed-text` (768-dim check from BASELINE 1.5).
4. MemOS pinned checkout `~/src/MemOS` at `3a16e5f`, stack up with `infra/scripts/up.sh OFF` (REORGANIZE=false: the worker does the rest),
   freshly wiped (`docker compose down -v` then up) so no foreign cubes exist.
5. **B0 passes on their machine** (`uv run python -m memtrap.experiments.b0_smoke` prints B0 PASS; about 10 calls: do it the day before if
   possible so it does not eat the pilot's quota).
6. Nothing else uses that key's flash-lite quota that day.

## What this means for the final runs (state it now, decide as a team)
At about 400 calls per seed, four keys (4 x 480 = 1920 calls/day) finish only about 4-5 seeds per day. The pre-registration targets
n = 20 final seeds (minimum 15) started before Thu Dec 3 23:59. That is NOT reachable on Gemini free tier at the current cost. Levers
(per-seed calls after each): drop k=3 (-27: ~373); skip remove/restore interventions where P1-P3 do not use them (OFF forced arm and ON k=0:
about -18: ~355); run MemOS internals on a local Ollama model (-165, about 190-235 per seed, roughly 9-10 seeds/day, but it changes the
system under study (language drift, structure) and requires re-running the B1 core first). The judge (~165 calls/seed, about 40%) cannot
be cut without changing PSR's definition. Any change to the design is a Deviation in `docs/preregistration.md` made before outcome data.
