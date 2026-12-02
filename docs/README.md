# Parallel tasks: who does what (Dec 1 evening → Dec 2)

Every task below runs **at the same time** on a different person's machine and API key. None of them waits on another, except where a file says so.

| Task file | Owner | Needs Docker? | Gemini calls | When |
|---|---|---|---|---|
| `TASK_B2_gate.md` | Teammate 1 | No | ~250 (one day of one key) | **Tonight**: it's the go/no-go gate |
| `TASK_PILOT_SEED.md`, seed **1002** | Teammate 2 | Yes | ~280 | Tonight if B0 passes, otherwise tomorrow |
| `TASK_PILOT_SEED.md`, seed **1003** | Teammate 3 | Yes | ~280 | Tonight if B0 passes, otherwise tomorrow |
| `TASK_PILOT_SEED.md`, seed **1004** | Teammate 1 | Yes | ~280 | **Tomorrow** after the quota reset (B2 uses today's) |
| `TASK_B4_labeling.md` | Teammates 2 + 3 (independently) | No | 0 | While your seed runs, since it's mostly waiting |
| `TASK_poster_draft.md` | Teammate 1 | No | 0 | While B2 runs |
| Seeds 1000 + 1001, judge-scope check, merging | Chitsimran | Yes | own key | After his quota resets |

## Rules for everyone (from `CLAUDE.md`; read §11 once)

1. **Start Claude Code from inside your own `mem-trap/` clone.** Never from a parent folder: a stale spec file once got loaded that way.
2. **Use your own Gemini key(s).** You may use more than one key, including keys from a second Google account, to get more quota (CLAUDE.md §7). Never share or paste a key anywhere, and never give a key to another teammate. Record every key change (fingerprint, seeds, time) in `docs/memos_audit.md` under Key custody.
3. **Don't change any code, prompt, payload, stimulus or decision rule.** If something breaks, stop and tell Chitsimran. Don't work around it.
4. **Don't look at outcome numbers** (BCR, PSR, P1–P3) for pilot or final seeds. Progress output shows health fields only, on purpose. B2 is the one exception: its results are the gate.
5. **Push results to your own branch** (`<task>-<your-name>`). Never push to `main` or `baseline`.
6. Before you start: `git checkout baseline && git pull`.
