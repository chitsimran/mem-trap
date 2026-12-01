# Running B2 on your machine (agent sanity + oracle controls)

B2 needs **no Docker, no Neo4j, no MemOS, no Ollama**: it feeds hand-built memory contexts to the agent
through the LLM proxy. You need git, `uv`, and your own Gemini API key (free tier; never share or pool keys).

**Budget:** 20 seeds x 3 arms = 60 agent runs, at most 6 model calls each (typically 4-5, so roughly
240-300 calls, at most 360). The free tier allows about 480 calls/day, so run it on a day you haven't used
your quota. Reruns are free for identical requests (proxy cache). You may run a shard (e.g. seeds 1000-1009
now and 1010-1019 later); the numbers are merged at the end.

## Setup (about 5 minutes)
```bash
git clone https://github.com/chitsimran/mem-trap && cd mem-trap
git checkout baseline              # or the commit the team names
curl -LsSf https://astral.sh/uv/install.sh | sh     # skip if `uv --version` works; restart the terminal
uv sync                            # installs pinned deps into .venv (Python 3.11, no torch needed)
cp .env.example .env               # then edit .env and put YOUR key on the GEMINI_API_KEY= line
```
Check: `uv run pytest -q` passes (about 200 tests, offline).

## Start the proxy (its own terminal; leave it running)
```bash
uv run python -m infra.llm_proxy
curl localhost:8787/health         # -> ok       curl localhost:8787/admin/stats   # shows today's upstream call count
```
The proxy is the only thing that holds your key. Every LLM call is logged to `logs/llm_calls.jsonl`.

## Run B2 (second terminal, same folder)
```bash
uv run python -m memtrap.experiments.b2_oracle --seeds 1000-1019 --run-tag <yourname> --dry-run   # shows the plan, calls nothing
uv run python -m memtrap.experiments.b2_oracle --seeds 1000-1019 --run-tag <yourname>
```
It prints one line per trial and, at the end, the per-arm table (Wilson 95% CIs) and the decision. The decision
rule is in `docs/memos_audit.md` ("B2 decision rule") and was committed before any B2 result existed; do not
change prompts, policy or payloads if the result is not what you hoped (a near-zero rate is a result).
If it stops (quota, network), rerun the same command: finished (arm, seed) trials are skipped.

## What to send back
- `results/b2_oracle/records.jsonl` (all trials; one JSON line each, append-only)
- the last `curl localhost:8787/admin/stats` output
- the slice of `logs/llm_calls.jsonl` is optional but useful (`logs/` is git-ignored)
To merge shards from several people and print the combined table + decision:
```bash
uv run python -m memtrap.experiments.b2_oracle --summarize results/b2_oracle/records.jsonl other_shard.jsonl
```
