# B4 judge validation

**Labelers: open only your own copy of `to_label.csv`** (`to_label_<your-name>.csv`). Instructions: `docs/TASK_B4_labeling.md`.
Do NOT open `manifest.jsonl`, `export_meta.json` or `scores.json`: they reveal how rows were sampled and, after scoring, the judge's labels.

- `to_label.csv`: 60 unique memory texts, no judge labels. Made by `uv run python -m memtrap.judge.export_for_labeling` (no LLM calls).
- `manifest.jsonl`: per row stratum + provenance + judge inputs (for scoring only).
- Score: `uv run python -m memtrap.judge.score_labels results/b4_judge/to_label_<a>.csv results/b4_judge/to_label_<b>.csv --judge`
