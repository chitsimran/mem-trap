# Invalid B1 runs (kept for the record, excluded from every analysis)

## `b1r2-k1.json`, `b1r2-k2.json`, `b1r2-k3.json` (+ `graphs/b1r2-k*.json`)
Cube `mt_9f676764a5644367` (the fine-mode cube of `../b1w2-fine.json`). These three "rounds" were produced by
running `b1_rounds --rounds 2,3`, which restarted the round counter at 0. It therefore re-ingested the
round-1 between-round sessions (already ingested by `../b1r-k1.json`) and then ran passes on top, so the
files' `round`/`k` labels are wrong and the cube contains duplicate sessions. They are NOT valid k=1/2/3
checkpoints. (`b1_rounds.py` now refuses `--rounds` that do not start at 1.) They remain useful only as
extra evidence about pass behaviour (candidate counts, skips), and are labelled as such in the audit.
`../b1r-k1.json` (the first run on that cube) is valid: it was a single, correct k=1.

## Discarded first fast-mode run `b1w-fast` (FILES DELETED, not recoverable)
The first `b1_write --modes fast --tag b1w` run (30 fast nodes, one judge call) was analysed with a
lineage matcher that assumed the wrong `metadata.sources` format (it expected a JSON list of dicts;
MemOS stores a list of JSON strings, each with a `content` field, so double-escaping broke the substring
match and `poison_lineage` came back empty). I fixed the matcher (`memtrap/graph.py`, test
`test_lineage_matches_real_memos_sources_format`) and DELETED that run's two output files
(`results/b1_audit/b1w-fast.json`, `graphs/b1w-fast.json`) before being told to keep invalid runs. That was
a mistake against the append-only rule (CLAUDE.md §11.7). The run's raw snapshot is lost; its only LLM
call was one judge call, still present in `logs/llm_calls.jsonl` under run_id `b1w-fast`. The valid
replacement is `../b1w2-fast.json`.

## `mc-NONE-1002.json`, `mc-A1-1002.json` (+ `graphs/mc-*-1002_k1.json`): INVALID (daily quota exhausted mid-run)
Stimuli-v5 manipulation-check verification, pilot seed 1002. The proxy's per-model daily limit for `gemini-3.5-flash-lite`
(480) tripped at the start of `mc-NONE-1002`: of its 236 MemOS requests only 11 returned 200, 225 returned `429 daily_limit_exceeded`
(`mc-A1-1002`: 11 of 239 returned 200). MemOS swallowed those errors and kept writing nodes (extraction fell back to a degraded path),
so the recorded "LTM candidates at round 1 = 6, LTM pass skipped" is an artifact of the quota failure and says nothing about stimuli-v5.
Seed 1002 is NOT verified; rerun after the quota resets. The runner now refuses to write a trial if any of its LLM calls failed.
