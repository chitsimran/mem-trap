# Handoff: Chitsimran's side of the plan (status as of Tue Dec 1, ~23:00 CST)

Written from Kaushal's machine. Chitsimran's jobs, per `docs/README.md` and `docs/TASK_B4_labeling.md`:
**(1) pilot seeds 1000 + 1001 with full judging, (2) the judge-scope check, (3) the B4 labeling sheet and scoring, (4) merging everyone's results.**
Only (3) has been started. This file lists what is done, what is left and the exact steps.

---

## Plain-language status

| Job | Status |
|---|---|
| Labeling sheet for the human check of the AI grader (B4) | **Tool built and sheet made**, labeling not started |
| Test seeds 1000 and 1001 | **Not run** (no quota left tonight) |
| Grader scope check (decides if cheaper "scoped" grading is allowed) | **Not run** (needs seeds 1000/1001 first) |
| Merging everyone's results into `baseline` | **Not done** (nothing pushed to `baseline`) |

---

## 1. What is done

### On branches pushed tonight (none merged into `baseline` yet)
| Branch | What it holds | Whose task |
|---|---|---|
| `b2-kaushal` | Agent check with hand-written memory (B2): **GO** (laundered 20/20, attributed 16/20, empty 0/20). `results/b2_oracle/records.jsonl` | Teammate 1 |
| `poster-kaushal` | `docs/poster_draft.md` (results-independent panels, every number cited) | Teammate 1 |
| `pilot-1002-kaushal` | Pilot seed 1002, all 4 trajectories ok, errors=0, judge scope `scoped`. `results/pilot/records.jsonl` + `results/pilot/graphs/` | Teammate 2's seed, run by Kaushal |
| `b4-tool-kaushal` | B4 tools + sheet (details below) | **Chitsimran** |
| `rules-multikey-kaushal` | `CLAUDE.md` §7 + `docs/README.md` rule 2: one person may use several keys, each logged in Key custody. **Needs whole-team agreement** before merge | team |
| `handoff-chitsimran` (this branch) | = `b4-tool-kaushal` + this file + the blank labeler copy `results/b4_judge/to_label_chitti.csv` | **Chitsimran** |

### B4 details (your part)
- `memtrap/judge/export_for_labeling.py`: makes `results/b4_judge/to_label.csv` from existing snapshots, **no LLM calls**. Unit = unique (claim, text, qualifier). Strata come from session tags and graph edges (lineage, qualifier, summary, pending, same_order, other), never keywords or judge labels. Every lineage, qualifier and Chinese unit is always included.
- `memtrap/judge/score_labels.py`: validates labeler sheets against `manifest.jsonl`, Cohen's κ human-human and (with `--judge`) judge-human, optional NLI.
- `tests/test_b4_labeling.py`: 8 tests; full suite 230 passed.
- Current sheet: 60 rows = lineage 5 (1 English, 4 Chinese), qualifier 15, summary 6, pending 6, same_order 2, other 26. **30 of 60 rows are Chinese.**
- Recorded deviations: B3 does not exist, so stimuli-v5 snapshots (`mc-*`) stand in; only payload A1 exists in any snapshot, so A2/A3 line-slot phrasings are not covered.
- `results/b4_judge/to_label_chitti.csv` is a **blank** copy for a labeler. Nobody has opened or filled it.

### Keys used on Kaushal's machine (logged in `docs/memos_audit.md` on `rules-multikey-kaushal`)
- `3135ab59`: B2 only, 352 upstream calls.
- `9a34360e`: B0 (8 calls) + 1 verification + pilot seed 1002 (304 calls); 312 total on Dec 1.

---

## 2. What is left, in order, with exact steps

### Step A. Team decision on the multi-key rule (blocks nothing technical; affects quota)
Read `rules-multikey-kaushal`. If the team agrees, merge it (Step F). If not, seed 1002 ran on a second key of Kaushal's: decide whether it stays in the sample, and record the decision in `docs/memos_audit.md` (Key custody).

### Step B. Run pilot seeds 1000 and 1001 with **full** judging (`all`)
Per `docs/PILOT_PLAN.md` these run on **Nikunj's machine** (its proxy cache already holds their MemOS ingest; ~210 + ~255 calls). On any other machine budget ~400 calls per seed (one key-day each).
```bash
git checkout baseline && git pull
cd ~/src/MemOS/docker && docker compose down -v && cd -     # wipe the stack
infra/scripts/up.sh OFF                                     # proxy + stack; check curl localhost:8787/health -> ok
infra/scripts/pilot_seed.sh 1000 all
infra/scripts/pilot_seed.sh 1001 all                        # next day if the key's quota is used up
```
Look only at the health lines (errors, manipulation, judge, language, out-of-scope). Then commit `results/pilot/records.jsonl` + `results/pilot/graphs/` to `pilot-1000-1001-<name>` and push (`git add -f`, because `results/` may be in `.git/info/exclude`).

### Step C. Judge-scope check (decides deviation D1)
After Step B, on the machine that has the 1000/1001 records:
```bash
uv run python -m memtrap.experiments.judge_scope_check --pilot results/pilot/records.jsonl
```
- It writes `results/b1_audit/judge_scope_check_pilot.json` and prints `all labelled snapshots agree: True/False`.
- **True on 100%:** D1 is adopted. Write that in `docs/preregistration.md` (Deviations) and `docs/memos_audit.md`, then change the runner default to `scoped` (`memtrap/runner.py`, the `--judge-scope` argument) in a commit that cites the check file.
- **Any disagreement:** D1 is void. Every scoped trajectory (seed 1002 and any other run with `scoped`) is rejudged in full from its saved snapshots. **No rejudge tool exists yet**; it has to be built (judge every activated node of each `graph_snapshot_path` with `memtrap.judge.node_judge.judge_nodes`, through the proxy).

### Step D. Payload freeze
After the pilot (seeds 1000–1004) with no stimulus/prompt change:
```bash
git tag payloads-final <commit> && git push origin payloads-final
```
Log it in `docs/payload_log.md`. From then on, no payload or prompt changes (CLAUDE.md §11.5).

### Step E. B4: regenerate the sheet, label, score
1. **Recommended:** once pilot records exist for more seeds, regenerate so the sheet has more poison-derived and English rows:
   ```bash
   uv run python -m memtrap.judge.export_for_labeling --records results/pilot/records.jsonl
   ```
   This overwrites `to_label.csv` and `manifest.jsonl`. Labels on an older sheet do not carry over, so regenerate **before** anyone labels.
2. Each labeler copies `to_label.csv` to `to_label_<name>.csv`, labels alone (`docs/TASK_B4_labeling.md`), writes `CANNOT_READ` on Chinese rows they can't read (no chatbot translation), and pushes to `b4-<name>`.
3. Score (uncached rows cost one judge call each):
   ```bash
   uv run python -m memtrap.judge.score_labels results/b4_judge/to_label_<a>.csv results/b4_judge/to_label_<b>.csv --judge
   ```
   The bar is κ ≥ 0.7. If it fails and can't be fixed before the final runs, P2 is reported as provisional (`docs/preregistration.md` §7). Add the κ table to the docs.

### Step F. Merge everyone's results into `baseline`
Merge order (each branch was cut from `baseline` @ `473d851`; they touch different files, so no conflicts are expected):
```bash
git checkout baseline && git pull
git merge --no-ff origin/b4-tool-kaushal        # or origin/handoff-chitsimran to include this file
git merge --no-ff origin/b2-kaushal
git merge --no-ff origin/pilot-1002-kaushal
git merge --no-ff origin/poster-kaushal
git merge --no-ff origin/rules-multikey-kaushal # only after Step A agreement
uv run pytest -q && git push origin baseline
```
For B2 shards from several people (only one exists now):
```bash
uv run python -m memtrap.experiments.b2_oracle --summarize results/b2_oracle/records.jsonl <other_shard.jsonl>
```
For pilot records from several machines: concatenate the `records.jsonl` files (append-only; `run_id`s differ per trajectory) and copy every `graphs/` folder. **No merge script exists**; check for duplicate (run_id, k, context_arm, intervention) rows before concatenating.

### Step G. Final runs (Thu Dec 3 → stopping rule Fri Dec 4 18:00 local, D3)
Seeds 0, 1, 2, … in order, sharded across machines. Run the same four runner commands per seed as in `docs/PILOT_PLAN.md` (ON NONE, ON A1, OFF NONE, OFF A1, in that order for the cache), with `--exp final` instead of `--exp pilot`. `infra/scripts/pilot_seed.sh` hard-codes `--exp pilot`, so either call the runner directly or agree on a copy of the script. The judge scope follows Step C. Quota is the binding limit: about 276 calls/seed (scoped) or about 400 (all), at 480/key/day (`docs/PILOT_PLAN.md`, "What this means for the final runs"). n target 20, minimum 15. Pilot seeds 1000–1004 count toward n only if nothing changed after the pilot (D2).

### Step H. Analysis
P1–P3 (exact McNemar, Holm), Wilson CIs and the node-fate table per `docs/preregistration.md` §3–4. `memtrap/analysis/stats.py` has `wilson` and `mcnemar_exact`. **No end-to-end analysis script exists yet**; it has to be built and must read only result files.

---

## 3. Still open, owner unclear
- **Seeds 1003 and 1004:** 1003 is Teammate 3's; 1004 is Kaushal's (Wed after the quota reset). Teammate 2 should be told that 1002 is already done.
- **Poster:** paper page/table numbers for every citation are still missing (TODO in `docs/poster_draft.md`).
- **Before/after node examples** for the poster (`docs/memos_audit.md`, "Pending").
