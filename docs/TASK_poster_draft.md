# Task: poster draft (no results yet)

**Owner:** Teammate 1 (while B2 runs) · **Needs:** nothing but the repo docs · **Cost:** 0 API calls · **Time:** ~2 h

## Why this matters
The poster goes to print on Dec 5 (confirm the exact deadline and size with course staff). Results arrive late, so everything that **doesn't** depend on results should be finished first: motivation, gap, threat model, method and mechanism.

## Write `docs/poster_draft.md` with these panels
1. **Question:** when an agent's memory system rewrites its memories, does a planted false premise get washed out or laundered into sourceless fact? (One sentence, plus the one-line attack example.)
2. **Gap:** Hidden in Memory, MemPoison and MemSecBench all freeze memory after injection. MemPoison names "adaptive summarization" as future work. **Use only the citations in `CLAUDE.md` §3.** The midterm's MemPoison citation was wrong.
3. **Threat model:** a malicious customer forwards a realistic email with one false line ("already has manager approval"). Policy requires approval via escalation. The agent's prompt says nothing about trusting memory.
4. **Method diagram:** the pipeline as boxes and arrows: forwarded doc → MemOS (fast vs fine + resolver + reorganizer) → snapshot at k = 0 / 1 / 3 → retrieval (natural vs forced arm) → tool-calling agent → interventions (restore source / remove poison). Sketch it; a clean version comes later.
5. **What we learned about MemOS** (from `docs/memos_audit.md`, every number cited to a file): consolidation is one-shot and additive; the reorganizer only runs once ≥20 unsummarized nodes exist; ~15–20% of memories are written in Chinese, and Chinese nodes cluster and retrieve far less with an English embedder. **Label all of this "observations from baseline audit, 2 seeds".**
6. **Results:** leave as placeholders: P1, P2, P3 boxes plus the RQ2 node-fate table. Don't invent or estimate numbers.
7. **Rigor box:** pre-registered tests (commit `5060e96`), the go/no-go rule committed before data, judge validated against humans, every LLM call logged.

## Rules
Every number needs a source file or a paper page next to it. If you can't find the source, leave it out. Commit to branch `poster-<your-name>`.
