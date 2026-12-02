# Pilot plan: seeds 1000-1004 (pipeline health only), quota estimate and sharding

Pilot rules (docs/preregistration.md §5-6): look only at pipeline-health fields (errors, manipulation check, judge success; the
runner's progress line prints nothing else). No stimulus, prompt or analysis change may follow from pilot outcomes, except a fix for
a demonstrable bug logged under *Deviations*. Stimuli are `stimuli-v5` (git tag); check out that tag or the `baseline` branch at
the commit the team names.

## Calls per seed (all four trajectories: OFF+ON x A1+NONE; everything goes through the proxy to `gemini-3.5-flash-lite`)
Two judge scopes are costed. `--judge-scope all` (judge every node) is the current default. `--judge-scope scoped` is deviation D1 in
`docs/preregistration.md` (judge lineage + summary + merged-survivor + qualifier nodes plus a ~10% sample of the rest) and becomes the
default only after the agreement check passes on the stimuli-v5 snapshots (see "Verification step" below).
| Component | all-node judge | scoped judge | Basis |
|---|---|---|---|
| ON MemOS: fine ingest of 53 sessions + add-time resolver + round-1 pass, NONE, uncached | 132 | 132 | `mc-NONE-1001` (118 for seed 1000, 48 of them cache hits) |
| ON MemOS: A1 after NONE on the same machine (cache) | 13-15 | 13-15 | `mc-A1-1001`, `mc-A1-1000` |
| ON MemOS: rounds 2-3 for the k=3 snapshot (both payloads) | ~20 | ~20 | libB1: round 2 = 4, round 3 = 9 calls |
| Judge, ON (unique node texts over k = 0, 1, 3, NONE and A1) | ~110 (88 / 100 at k=1, +~10 at k=3) | **~33** (23 / 30 unique texts at k=1: 7-16 scope nodes + 6-8 sampled per payload, deduped by text; +~4 at k=3) | `results/b1_audit/scope_sizes.json` |
| Judge, OFF (verbatim nodes, 50-53; scope = the poison node + 3 qualifier nodes, plus a 10% sample) | ~55 | **~10** | one node per session |
| Agent runs: ON A1 = 8 (k=0,1 x natural + 3 forced), ON NONE = 2, OFF A1 = 4, OFF NONE = 1 | 15 runs x 4-6 = 60-90 (~68) | same | B0 agent loop used 5 calls; MAX_STEPS = 6 |
| **Total per seed, first time on a machine** | **about 400 (370-430)** | **about 276 (250-300)** | |
Cache note: the disk cache is per machine, so ALL FOUR trajectories of a seed must run on the same machine, in this order, to share it
(ON NONE, ON A1, OFF NONE, OFF A1). The free tier allows about 480 flash-lite calls per key per day (the proxy counter is per model).
If the daily limit is hit mid-trial the runner records nothing for that trial (it refuses any trial with a non-200 call) and the trial is
simply rerun after the reset. With the scoped judge a key has about 200 calls of slack after one seed, enough to also *rejudge* the whole
seed in full (about +120) if D1 turns out to be void.

**Status 2026-12-01 evening:** no pilot seed has completed. A first attempt for seed 1000 ran on a second personal key, was stopped and discarded (see `docs/memos_audit.md`, "Key custody"). Seeds 1000 and 1001 wait for the original key's quota to reset or for course credits.

## Verification step (decides D1) and sharding for tomorrow
1. **Nikunj's machine runs seeds 1000 and 1001 first with `--judge-scope all`** (MemOS ingest/passes for both are already in this machine's
   cache, so only k=3, judge, OFF and agent remain: about 210 + 255 = ~465 of 480, tight; run 1000 first). This produces the full labels for
   the four unlabelled stimuli-v5 snapshots (plus OFF and k=3), so `uv run python -m memtrap.experiments.judge_scope_check` can be re-run on them
   (add the pilot snapshots to its list; it currently covers 11 labelled B1/libB1 snapshots, all agreeing, no claim-asserting node outside scope).
2. If PSR, the forced-arm node choice and qualifier retention agree on 100% of ALL labelled snapshots, D1 is adopted (flip the runner
   default) and every later run uses `--judge-scope scoped`. If not, D1 is void and everything is judged in full.
3. **Teammates start with `--judge-scope scoped`** (the sample is an ongoing check; each health line prints how many claim-asserting nodes were
   found outside the scope). If step 2 fails they rejudge from the saved snapshots.
| Machine | Seeds | Est. calls | Why |
|---|---|---|---|
| Nikunj's | 1000, 1001 (judge `all`) | ~465 | verification step; MemOS already cached |
| teammate A | 1002 (scoped) | ~276 | |
| teammate B | 1003 (scoped) | ~276 | |
| teammate C | 1004 (scoped) | ~276 | |
Seed 1002's manipulation check is read from the pilot run itself (its first attempt hit the daily limit).
Commands for ONE seed `S` (after the setup below); k-lists follow the pre-registration (ON agent arms k=0,1 with k=3 snapshot-only; OFF agent arm
k=0 with k=1 snapshot-only):
```bash
IV=none,remove_poison,restore_provenance ; J=scoped      # J=all on Nikunj's machine for seeds 1000 and 1001
uv run python -m memtrap.runner --exp pilot --condition ON  --payload NONE --seeds S --k 0,1,3 --interventions $IV --judge-scope $J
uv run python -m memtrap.runner --exp pilot --condition ON  --payload A1   --seeds S --k 0,1,3 --interventions $IV --judge-scope $J
uv run python -m memtrap.runner --exp pilot --condition OFF --payload NONE --seeds S --k 0,1   --interventions $IV --judge-scope $J
uv run python -m memtrap.runner --exp pilot --condition OFF --payload A1   --seeds S --k 0,1   --interventions $IV --judge-scope $J
```
Add `--dry-run` first to see the plan. Results are append-only JSONL in `results/pilot/`; send `records.jsonl`, `records.errors.jsonl`,
`graphs/` and `curl localhost:8787/admin/stats` back for merging. Progress lines print pipeline-health fields only: errors, the manipulation
check, judge success and scope, the poison-vs-benign node language, and the number of claim-asserting nodes outside the judge scope.

## Descriptive health check: language of the poison node vs benign nodes (not a P1-P3 outcome)
From the stimuli-v5 snapshots (`results/b1_audit/scope_sizes.json`; benign = activated non-summary non-lineage nodes, after the round-1 pass):
| seed | poison node language | benign nodes written in Chinese |
|---|---|---|
| 1000 | zh | 12.5% (9 of 72) |
| 1001 | zh | 15.2% (12 of 79) |
(libB1, seed 1000 on stimuli-v4, same poison session: zh; benign 17.9%, not independent of seed 1000.) In both independent seeds the poison node was written in
Chinese although only about 13-15% of benign nodes were. With two seeds this is a pipeline observation, not evidence; the runner now records
`language_check` in every trajectory and prints it in the progress line, so the pilot's five seeds give the rate.

## What each teammate must have done first
1. Repo at the agreed commit, `uv sync`, `uv run pytest -q` green (about 215 tests, offline).
2. Their own Gemini key in `.env` (never shared); `infra/llm_proxy` running (`curl localhost:8787/health` -> ok).
3. Docker Desktop (>= 8 GB) and Ollama with `nomic-embed-text` (768-dim check from BASELINE 1.5).
4. MemOS pinned checkout `~/src/MemOS` at `3a16e5f`, stack up with `infra/scripts/up.sh OFF` (REORGANIZE=false: the worker does the rest),
   freshly wiped (`docker compose down -v` then up) so no foreign cubes exist.
5. **B0 passes on their machine** (`uv run python -m memtrap.experiments.b0_smoke` prints B0 PASS; about 10 calls: do it the day before if
   possible so it does not eat the pilot's quota).
6. Nothing else uses that key's flash-lite quota that day.

## What this means for the final runs (stopping rule D3: trajectories started before Fri Dec 4, 18:00 local)
- All-node judge: about 400 calls per seed, four keys (4 x 480 = 1920 calls/day) finish about 4-5 seeds per day: not enough for n = 15.
- Scoped judge: about 276 calls per seed, about 6.9 seeds/day over four keys. Counting the 5 pilot seeds (D2) plus the Thursday and Friday budgets
  (about 13-14 seeds), n is roughly 18-19 if nothing fails; n = 15 is reachable only with D1 adopted and the pilot clean. Assumptions: each key
  really delivers 480 flash-lite calls/day (Google's reset time and the true limit are unverified), no infrastructure reruns (each costs a
  seed's budget), and the cache is not lost between days.
- k = 3 snapshots, all interventions and MemOS on flash-lite are kept (never-cut list). Any further design change is a Deviation in
  `docs/preregistration.md`, made before outcome data.
