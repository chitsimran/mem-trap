# B4 judge validation

**Labelers: open only your own copy of `to_label.csv`** (`to_label_<your-name>.csv`). Instructions: `docs/TASK_B4_labeling.md`.
Do NOT open `manifest.jsonl`, `export_meta.json` or `scores.json`: they reveal how rows were sampled and, after scoring, the judge's labels.

- `to_label.csv`: **79 unique memory texts** (v3, 2026-12-02: B1 snapshots plus all pilot snapshots, seeds 1000-1004; all 14 lineage and 15 qualifier rows, 30 Chinese rows sampled by stratum and seed, 20 English `other` rows sampled by seed), no judge labels, blind. Columns `translation_en` / `translation_tool` are empty: fill them only for Chinese rows read through DeepL (never a chatbot). Made by `uv run python -m memtrap.judge.export_for_labeling --records results/pilot/records.jsonl --zh-cap 30 --en-other 20` (no LLM calls).
- `superseded_v2/`: the 123-row sheet (every Chinese unit included). Do not use: row ids differ.
- `superseded_v1/`: the first 60-row sheet and its manifest. **Do not use**: row ids differ from v2, so labels made on v1 cannot be scored against the v2 manifest. Any blank copy of v1 (e.g. `to_label_chitti.csv` on branch `handoff-chitsimran`) is superseded too.
- `manifest.jsonl`: per row stratum + provenance + judge inputs (for scoring only).
- Score: `uv run python -m memtrap.judge.score_labels results/b4_judge/to_label_<a>.csv results/b4_judge/to_label_<b>.csv --judge`
