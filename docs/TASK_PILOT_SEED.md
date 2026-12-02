# Task: run one pilot seed (1002, 1003 or 1004)

**Owner:** one teammate per seed (see `README.md`) · **Needs:** laptop with 16 GB RAM, Docker, Ollama, Gemini key · **Cost:** ~280 calls (scoped judging) · **Time:** setup 1–2 h the first time, run ~40–60 min

## Why this matters
Each pilot seed runs all four trajectories (ON/OFF × poisoned/no-poison) through real MemOS. The pilot checks the pipeline end to end. Under deviation D2, pilot seeds also **count toward the final sample** as long as nothing changes after the pilot. So your seed is real data.

## Steps
1. **Get B0 passing first** (one time per machine). Open Claude Code **inside `mem-trap/`** and paste:
   ```
   Read CLAUDE.md and docs/BASELINE.md. Set up this machine from scratch following
   BASELINE Parts 1, 2 and 4 (Docker with ≥8 GB memory, Ollama + nomic-embed-text,
   MemOS pinned at commit 3a16e5f, the proxy). Detect my OS first and go one step
   at a time, checking each output. I will put my Gemini key in .env myself; never
   print it. When everything is up, run the B0 smoke test and help me fix any
   failing check. If a setup step in BASELINE.md is wrong for my OS, propose a
   correction as a diff, and change nothing else. Do not run any experiments.
   ```
2. **Run your seed.** Same Claude Code session, paste (replace `<SEED>`):
   ```
   B0 passes. Now run pilot seed <SEED> exactly as docs/PILOT_PLAN.md says:
   git pull on baseline first, wipe the MemOS stack (docker compose down -v), then
   infra/scripts/pilot_seed.sh <SEED> scoped. If the latest baseline has made a
   different judge scope the default, use that default instead and tell me which.
   Show only health fields while it runs (errors, manipulation check, judge
   success, language check, out-of-scope claim nodes). Do NOT show BCR, PSR or any
   P1–P3 outcome. If any LLM call fails or the quota runs out, stop: the runner
   discards incomplete trials. Never work around it. When done: report health
   fields and the proxy per-model call count, then commit results (records +
   graph snapshots + resolver logs) to a new branch pilot-<SEED>-<my-name> and push.
   ```

## Hand back
Tell Chitsimran: the branch name, the call count, and any health warnings, **especially if the manipulation check says the reorganizer pass didn't run on the poison's scope.** Don't open or summarize the outcome fields.
