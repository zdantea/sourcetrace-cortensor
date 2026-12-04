# SDK run evidence — OpenMinion 0.1.24, echo provider (2 Dec 2026)

SourceTrace executed end-to-end through the real OpenMinion SDK
(`openminion==0.1.24` from PyPI, Python 3.12, project venv). Two runs
with the same `--session-id` and data directory prove session resume.

## Commands

```bash
python -m sourcetrace.cli --provider echo --approval yes \
  --question "What does Cortensor Hackathon #5 ask builders to do, and how is the prize split?" \
  --url https://docs-v2.cortensor.network/ecosystem/hackathon-5/ \
  --out <out> --data <out>/data --session-id sourcetrace-sdk-run
# run twice; exit code 3 both times (see "Draft turn" below)
```

## What executed through the SDK (both runs)

From `trace-run1.jsonl` / `trace-run2.jsonl` (call/result pairs are the
ground truth):

1. `list_sources` — empty store on run 1.
2. `fetch_source` — real fetch of the Cortensor Hackathon #5 docs page:
   status 200, 8067 chars stored as `S1`, SHA-256 `1b4a1d92…`
   (`evidence.json`).
3. `read_source_chunk S1@0` — paged chars 0–900/8067 under the SDK's
   tool-message clip.
4. `save_note` — write tool stopped for `approval_callback`
   (`approval_id` recorded in trace), then saved after approval.
5. `list_sources` — `S1` present.
6. **Run 2 (resume):** same session id + data dir; `S1` reused with the
   same SHA-256 (content-addressed dedupe, no duplicate source).

Runtime boot evidence (106 tools loaded, storage migrations, gateway
turn dispatch) is in `console-run1.log` / `console-run2.log`.

## Draft turn — honest failure

The draft turn (`output_type=Brief`) fails under echo: the echo brain
replies `openminion: <prompt>`, which is not valid Brief JSON, so
`Agent.run` raises `AgentOutputValidationError`. SourceTrace catches it,
records an `error` trace event, writes `run-report-run*.json`, and exits
with code 3. Gathered evidence and trace survive. The model-backed
draft/verifier evidence (same tool implementations, real model) is in
`../model-run/`.

## Echo quirks observed (see BUILDING_BLOCKS.md / sdk-feedback/)

- `forced_tools` does not execute tools from natural-language prompts
  under the echo/mock brain; tools execute via the tool-command
  convention `tool <name> <json-args>` (openminion#934). The echo gather
  phase uses explicit tool-command turns.
- `AgentOutputValidationError` must be caught explicitly on structured
  turns (it is facade-exported on 0.1.24; our original export-gap claim
  on openminion#933 was corrected 2026-12-04).
- One gather turn replied "State machine error: RUNTIME_ERROR: LLM did
  not return structured output" after its tool executed; one
  tool-command turn (`read_source_chunk` offset 900) echoed the command
  without executing. Reply text ≠ execution; the trace decides.
- The same `approval_id` recurred across both runs for the same
  tool+args (deterministic derivation, observed).

## Files

- `trace-run1.jsonl`, `trace-run2.jsonl` — diagnostic trace per run
- `trace.html` — rendered trace viewer (run 2)
- `run-report-run1.json`, `run-report-run2.json` — run reports
- `console-run1.log`, `console-run2.log` — full SDK console output
- `evidence.json` — persistent evidence store after both runs
