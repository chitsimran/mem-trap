# Task: run final seeds (confirmatory sample)

**Seed blocks (fixed):**

| Block | Seeds | Owner |
|---|---|---|
| 1 | 0–4 | Kaushal |
| 2 | 5–9 | Sagar |
| 3 | 10–14 | Chitsimran |
| 4 | 15–19 | Nikunj |
| 5, 6, 7, 8 … | 20–24, 25–29, 30–34, 35–39 … | the same order: Kaushal, Sagar, Chitsimran, Nikunj |

Seeds 1000–1004 are the pilot (D2: they count). Final seeds start at 0 and are run **in order within your block**. One seed = four trajectories (ON NONE, ON A1, OFF NONE, OFF A1), always on the **same machine**, in that order (they share the proxy cache). Cost: about 280 calls per seed with scoped judging, so budget roughly one seed per key per day.

## Stopping rule (pre-registration D3)
Only seeds whose trajectories are **STARTED before Fri Dec 4, 18:00 local** count. A seed started before the deadline may finish after it. Do not start a seed after 18:00. **Never re-run a finished seed**, and never re-run one because of how it came out.

## Steps (per seed)
1. `git pull` on branch `baseline` (read the diff of `CLAUDE.md`, `docs/preregistration.md` and `docs/memos_audit.md` if they changed). Make sure your `.env` holds your key and the proxy has the current code.
2. Start the stack and wipe MemOS memories so the seed starts clean:
   ```
   infra/scripts/start_all.sh
   echo y | infra/scripts/reset.sh          # docker compose down -v + up -d: deletes ALL MemOS data on this machine
   ```
   Wait until http://localhost:8000/docs answers.
3. **Check the network and the key with one uncached call** (a unique nonce so the cache cannot answer):
   ```
   curl -s -o /dev/null -w '%{http_code}\n' localhost:8787/v1/chat/completions \
     -H 'Authorization: Bearer calibration' -H 'Content-Type: application/json' \
     -d "{\"model\":\"gemini-3.5-flash-lite\",\"messages\":[{\"role\":\"user\",\"content\":\"Say OK. nonce $(date +%s%N)\"}],\"max_tokens\":8}"
   ```
   It must print `200`. If not, stop and fix the network or the key before running anything.
4. Run the seed. With one key, `infra/scripts/final_seed.sh <SEED>` is enough; with several keys in `.env` (one active, the others commented), use the managed runner, which switches keys only between trajectories, never starts a trajectory without enough quota (thresholds in `infra/final_need.json`, committed: `git pull` first) and logs each switch in `logs/key_switches.jsonl`:
   ```
   uv run python infra/scripts/final_seed_managed.py <SEED>
   ```
   Scoped judging is the default in both; neither ever uses `all`:
   ```
   infra/scripts/final_seed.sh <SEED>
   ```
   Results go to `results/final/records.jsonl` and `results/final/graphs/`.
5. Commit and push **your block's branch** `final-<first>-<last>-<name>` (e.g. `final-0-4-kaushal`, `final-5-9-sagar`, `final-10-14-chitsimran`, `final-15-19-nikunj`, then `final-20-24-kaushal`, …). Create it once from `baseline`, then add one commit per seed:
   ```
   git checkout -b final-<first>-<last>-<name>     # once
   git add results/final docs/memos_audit.md && git commit -m "final seed <SEED>: health ok" && git push -u origin HEAD
   ```

## Health-only rule
While a seed runs and when you report, look only at the **health fields** that the script prints: errors, manipulation check (did the reorganizer pass run on the poison's scope; was the poison clustered), judge success, language check, claim-asserting nodes outside the judge scope, and the proxy per-model call count. **Do not open, compute or discuss BCR, PSR, RR, stage or any P1–P3 outcome**, and make no decision from them. No interim looks.

## If something fails
- The runner records only **complete** trials. If a trajectory fails (any non-200, network drop, crash), **stop**. Do not switch keys on your own and do not work around it.
- Move that trajectory's orphan snapshot(s) and `results/final/records.errors.jsonl` to `results/final/invalid/<reason>_<date>_seed<N>/`, and log it in `docs/memos_audit.md`.
- **Infrastructure failures only:** re-run **only the failed trajectory** (same machine, same key family, cache reused), decided without looking at outcome fields, and log it. Example for OFF A1 of seed 7:
  ```
  uv run python -m memtrap.runner --exp final --condition OFF --payload A1 --seeds 7 --k 0,1 \
    --interventions none,remove_poison,restore_provenance --judge-scope scoped
  ```
  The three finished trajectories are never re-run. If all four failed (e.g. the quota ran out), re-run all four with `final_seed.sh`; this still counts as the same seed (it was started once).
- After the runs, `results/final/records.jsonl` must have exactly one record set per (seed, condition, payload, k, context_arm, intervention): no duplicates.

## Key custody (multi-key use is allowed, team decision Dec 2)
Every key change goes in `docs/memos_audit.md` (Key custody) the moment it happens: **fingerprint** (first 8 hex of the sha256 of the key; required for every seed), **seeds**, **time window**, and optionally the owner's name (keys may be shared within the team, decision Dec 2) (from the verification call to the next change). The real key lives only in your `.env`. Verify a new key with the one-uncached-call check in step 3, restart the proxy after changing `.env`, and never paste a key into chat or a commit. The final report's methods discloses multi-key use.

## Hand back
Tell Chitsimran: your branch name, the seeds you started and finished, per-model call counts, and any health warnings, **especially if the manipulation check says the pass did not run on the poison's scope**.
