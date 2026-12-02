# Invalid pilot files

## `graphs/pilot-ON-NONE-1000_0.json`, `graphs/pilot-ON-NONE-1000_1.json`
Graph snapshots written by an INCOMPLETE trial: `pilot-ON-NONE-1000` (ON, NONE, seed 1000, `--judge-scope all`) was stopped by the
user's decision before it finished (the second personal Google key it ran on was discontinued, see `docs/memos_audit.md`, "Key custody").
The runner appends a trial's rows to `records.jsonl` only after the whole trial succeeds, so NO record exists for this run; these two
snapshots (k = 0 and k = 1) are orphans, moved here so that the rerun under the same run id does not collide with them
(`write_snapshot` refuses to overwrite). They are not results and must not be analysed.
