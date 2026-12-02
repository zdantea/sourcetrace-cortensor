# SDK model-backed run (single process)

Captured 2026-12-02. One process, OpenMinion 0.1.24 `APIRuntime`, provider
`openai` pointed at a free OpenAI-compatible relay
(`deepseek-v4.1-flash-free`) through a local pacing proxy (≥20s spacing,
503/520/524 retries). No paid model, no Portal.

What happened in this run:

1. **Gather** — the researcher agent called `fetch_source` on the official
   Hackathon #5 docs page (S1, 8,067 chars, sha256 `1b4a1d92…`), paged it
   with `read_source_chunk`, and saved a note through the
   `approval_callback` write path.
2. **Draft** — a second agent turn with `output_type=DraftBrief` (flat
   structured output) produced valid JSON: 6 claims, each ending with a
   citation id. The app converted it deterministically into a `Brief`.
3. **Verify** — a verifier agent re-checked every claim against S1:
   `OK 1`–`OK 5`, and a genuine `FIX 6` (the PR-contents claim omits the
   mandatory "Building Blocks Tested" and "What We Learned" notes).
4. **Publish** — the deterministic citation validator passed, and the
   publisher agent wrote `brief.md`/`brief.json` via the approval-gated
   `write_brief` tool. Exit code 0.

Files: `brief.md`, `brief.json`, `run-report.json`, `trace.jsonl`,
`trace.html`, `evidence.json`, `console-tail.log`.

Honest attempt history (same day, same setup): five earlier runs failed
before this one succeeded — (1) nested-schema draft answered in markdown,
(2) gather answered without fetching, (3) draft turn hit the SDK turn
budget ("Stopped") then timed out re-paging chunks, (4) gather turn
timed out at 600s on a slow relay, (5) nested schema again: prose, then
a leaked `tool_calls` envelope, then missing fields. The fixes that made
run 6 work are in the code and in `BUILDING_BLOCKS.md`: explicit JSON
contract in the drafter instructions, a flat `DraftBrief` output shape
(the SDK's own structured-output example uses flat string fields),
gather retry when the evidence store is empty, evidence excerpts inline
for the drafter, and a 1200s turn timeout for slow free relays.
