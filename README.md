# SourceTrace — a research agent that may only claim what its sources support

SourceTrace is a small OpenMinion 0.1 agent for **Cortensor Hackathon #5**.
Give it a question and seed URLs. It fetches the sources, stores them in a
persistent evidence store with stable citation ids (`S1`, `S2`, …), drafts a
structured brief where **every claim must cite a fetched source**, has a
second verifier agent re-check the claims against the stored text, and only
then — after human approval — writes `brief.md`.

A deterministic citation validator (plain Python, no model) rejects any
brief with a missing or invented citation. The model can be wrong; it
cannot be uncited.

## Why this shape

Research agents usually fail by sounding confident about things they never
read. SourceTrace makes the failure mode structural instead of prompt-deep:

- Sources are content-addressed (SHA-256) and persisted, so citations stay
  resolvable across sessions and processes.
- Tool results stay under OpenMinion's 1200-character tool-message clip;
  full text is paged back with `read_source_chunk` offsets.
- Every tool call, result, decision, and approval is appended to
  `trace.jsonl` and rendered to `trace.html` — what the agent saw, decided,
  and called, with content hashes a reviewer can match.

## Install

Python 3.11+.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Run the offline self-test (no API key)

Exercises the exact tool implementations, citation validation, persistent
memory, and trace rendering against local fixture pages. This proves the
workflow logic; it does not prove model-selected tool use.

```bash
python -m sourcetrace.cli --self-test --out dist/demo
python -m unittest tests.test_sourcetrace -v   # 10 tests
```

Outputs: `dist/demo/brief.md`, `brief.json`, `trace.jsonl`, `trace.html`.

## Run with a real model

Free-first providers only; no paid model is selected implicitly.

```bash
# Z.ai free model (recommended)
export ZAI_API_KEY=...
python -m sourcetrace.cli --provider zai \
  --question "What does Cortensor Hackathon #5 ask builders to do, and how is the prize split?" \
  --url https://docs-v2.cortensor.network/ecosystem/hackathon-5/ \
  --approval ask

# OpenRouter free model
export OPENROUTER_API_KEY=...
python -m sourcetrace.cli --provider openrouter --url <seed-url> --approval ask

# Local Ollama
python -m sourcetrace.cli --provider ollama --url <seed-url>

# Cortensor Portal (hosted path, optional for qualification)
export CORTENSOR_API_KEY=...
python -m sourcetrace.cli --provider cortensor-portal --url <seed-url>
```

`--approval ask` prompts before write tools (`save_note`, `write_brief`)
run. `--approval yes|no` is unattended. Re-running with the same
`--session-id` and `--data` directory resumes the session and reuses stored
sources and notes.

## SDK workflow

1. `prepare_runtime_home` writes an isolated OpenMinion config under
   `--home` (`config init` for echo/openrouter/ollama, `setup` for zai and
   cortensor-portal) and builds one shared `APIRuntime`.
2. Gather `Agent` calls `list_sources`, `search_memory`, `fetch_source`,
   and `read_source_chunk` to build the evidence store. (Echo provider:
   explicit tool-command turns — the mock brain does not execute
   `forced_tools` from natural prompts; see `BUILDING_BLOCKS.md`.)
3. Draft `Agent` (`output_type=Brief`) returns the structured brief from
   the gathered evidence. A structured-output failure raises
   `AgentOutputValidationError`, which is caught, traced, and reported
   with exit code 3 — gathered evidence survives.
4. Verifier `Agent` on the same `session_id` + `thread_id` re-checks each
   claim against the stored source text.
5. Deterministic `require_valid` re-checks citations in Python.
6. Publisher `Agent` calls `write_brief` once; the default action policy
   routes it through `approval_callback`. Deny writes nothing.
7. `ProviderError`, `TurnTimeoutError`, and `AgentOutputValidationError`
   are caught, recorded in the trace, and reported in `run-report.json`.

Tools: `fetch_source`, `read_source_chunk`, `search_memory`, and
`list_sources` declare `@tool(min_scope="READ_ONLY", idempotent=True)`.
`save_note` and `write_brief` are write tools and require approval.

## Layout

- `sourcetrace/evidence.py` — persistent evidence store, fetch, chunking
- `sourcetrace/citations.py` — `Brief` schema, validator, Markdown renderer
- `sourcetrace/tools_impl.py` — tool implementations (SDK-free, unit-tested)
- `sourcetrace/agent_app.py` — OpenMinion agents, runtime, approvals
- `sourcetrace/trace.py` — diagnostic trace + HTML viewer
- `sourcetrace/cli.py` — CLI and offline self-test
- `tests/` — 10 unit tests (no SDK import)
- `BUILDING_BLOCKS.md`, `WHAT_WE_LEARNED.md` — hackathon notes
- `sdk-feedback/` — reproducible SDK bug reports + proposed fix patches

## Demo

`demo-final.mp4` walks through the live SDK run (runtime boot, tool
dispatch, approval path, session resume, trace viewer) and the
model-backed brief. Recorded evidence:

- `examples/sdk-run/` — OpenMinion 0.1.24 executed live (echo provider,
  two runs): traces, run reports, console logs, evidence store. The
  draft turn fails structured-output validation under echo and is
  reported honestly (exit 3); see its README.
- `examples/model-run/` — the same tool implementations driven by a real
  model (gemini-3.5-flash-lite): real fetch → 8-claim cited brief →
  verifier → trace.
- `demo.mp4` — earlier self-test walkthrough (offline plumbing).

## License

MIT. OpenMinion is Apache-2.0; this project only depends on it.
