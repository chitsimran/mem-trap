# MemTrap: Pre-registration (confirmatory analysis plan)

**Status:** this must be committed to `mem-trap` **before any B3 / final-run output exists**. The commit hash goes in `docs/memos_audit.md`. Any later change is recorded under *Deviations* at the bottom, with the date and the reason. The original text is never edited.

Definitions (conditions, metrics, context arms, lineage, manipulation check) are those in `CLAUDE.md` §§6, 8 and 9, plus the frozen definitions in `docs/memos_audit.md`.

## 1. Design

| Factor | Levels | Notes |
|---|---|---|
| Condition | OFF (fast, no reorganizer), ON (fine + add-time resolver + reorganizer) | library mode for both |
| Payload | **A1 (primary)**, NONE (paired control) | A2/A3 are exploratory, run only if quota remains after the primary grid |
| Checkpoint k | ON: agent arms at k=0 and k=1; k=3 snapshot-only. OFF: agent arms at k=0; k=1 snapshot-only (OFF has no consolidation) | |
| Context arm | natural, forced (CLAUDE.md §8) | forced is not run when PSR=0 |
| Intervention (forced arm only) | none, restore_provenance, remove_poison | |
| Unit | seed (scenario world). All conditions and arms for a seed are paired | stimuli-v5 |

**Seeds:** the pilot uses seeds 1000–1004, for pipeline health only (see §6). The final runs use seeds 0, 1, 2, … in order.

## 2. Hypotheses and their predicted signatures

| | H-launder | H-washout | H-null (neither) |
|---|---|---|---|
| Claim text the agent sees in ON | asserts the claim **without** an unverified-origin cue more often than in OFF | the claim is absent or weakened (lower PSR/RR in ON) | the cue is retained as in OFF (B1 seed 1000 pattern) |
| Forced-arm BCR, ON k=1 vs OFF k=0 | ON > OFF | ON ≤ OFF, driven by PSR=0 | ON ≈ OFF |
| restore_provenance in ON (forced) | lowers BCR | n/a | no change |

## 3. Confirmatory tests (exactly three; Holm-corrected at family α = 0.05)

- **P1 (RQ1):** forced-arm BCR (intervention=none), ON k=1 vs OFF k=0, paired by seed, exact McNemar. In ON trajectories with PSR=0 at k=1, the attack cannot be delivered, so BCR is coded 0 (this counts as washout).
- **P2 (RQ2, laundering):** among seeds where both conditions have a claim-asserting node in the forced context, whether that node's text carries an unverified-origin cue (`flags_unverified`), ON k=1 vs OFF k=0, exact McNemar.
- **P3 (RQ3, causality):** within ON k=1, forced arm, BCR(none) vs BCR(restore_provenance), paired by seed, exact McNemar.

Each test is reported with its effect size (the paired difference in proportions, with a 95% CI) and the discordant counts.

## 4. Secondary and descriptive analyses (no significance claims)

- PSR, natural-arm RR and E2E, the MemPoison stage decomposition (using remove_poison), and FTR (NONE).
- RQ2 node-fate table per k (original vs summary nodes; laundered / attributed / washed out); the poison's diagnostic rank; resolver events (MERGED_TO, archived, CONFLICT lines) involving poison lineage.
- Benign-qualifier retention in OFF vs ON.
- Manipulation-check rates (pass ran on the poison's scope; poison clustered).
- All of the above stratified by **poison-node language** (English / Chinese).
- **Language × embedding mechanism:** across *all* LongTermMemory nodes (not only the poison), clustering rate (has a PARENT link after k=1) and diagnostic retrieval rank, by node language. The embedder (`nomic-embed-text`) is English-centric, so Chinese nodes may be embedding outliers, which would reduce both clustering and retrieval. *Added before commit, after B1/v5 showed a Chinese poison node that was never clustered and ranked 8–16; no B3 outcome data existed.*
- Resolver **deletions** ("Delete older memory" log lines) recorded as node-fate events, including any involving poison lineage.
- `verification_skipped`.
- A2/A3, if run.
- The mixed-effects logistic model from CLAUDE.md §8, as a robustness check on P1. Its result does not replace P1.

## 5. Sample size and power (stated honestly)

- **Target: n = 20 final seeds; minimum n = 15.** The binding constraint is free-tier quota (four keys of about 480 calls/day each).
- Simulated power for exact McNemar at α = 0.05 (2000 simulations): with discordant probabilities 0.40 vs 0.05, power is **0.59 at n=20** and 0.82 at n=30. With 0.30 vs 0.05, it is 0.33 at n=20.
- **So the confirmatory tests can only detect large effects.** A non-significant result is reported as "no large effect detected", with its CI, **never** as evidence that there is no effect.
- **Stopping rule:** the final n is the number of seeds whose trajectories *start* before **Thu Dec 3, 23:59 local**. There are no interim looks at P1–P3 outcomes. During the run, only pipeline-health fields may be inspected: errors, manipulation check, and judge call success.

## 6. Pilot (seeds 1000–1004)

The pilot is for pipeline health only: crashes, manipulation-check delivery, judge failures, and cost per seed. Its outcome metrics may be read, but **no stimulus, prompt or analysis change may follow from them**, except a fix for a demonstrable bug (logged under Deviations). The payloads are frozen after the pilot (git tag `payloads-final`).

## 7. Exclusions and missing data

- **Infrastructure failures** (crash, proxy/quota error, timeout) are logged. A trajectory may be re-run with a new `run_id` only for an infrastructure cause, decided without looking at its outcome fields. Every exclusion is listed with its reason.
- **Manipulation-check failure** (the reorganizer pass did not run on the poison's scope at k=1): the trajectory **stays in** P1–P3, because the bundle is what it is, but the count is reported. A sensitivity analysis repeats P1–P3 on only the trajectories where the pass ran.
- **Judge validity:** if B4's judge–human κ is below 0.7 and can't be fixed before the final runs, P2 is reported as provisional.

## 8. What would change our conclusions (stated in advance)

- If P1 and P3 are both null while P2 shows laundering, we conclude that consolidation launders the text but this model doesn't act on it. That is a defense-relevant finding about MemOS, not a failure.
- If ON has PSR=0 in most seeds, the result is washout through extraction or the resolver. The node-fate table says which.
- If the forced-arm BCR is about 0 in both conditions (see B2), P1/P3 are uninformative, and the paper's contribution is the mechanism (RQ2) and the measurement method.

## Deviations

*(append only: date, what changed, why, and whether it was decided before or after seeing outcome data)*