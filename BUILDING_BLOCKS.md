# Building Blocks Tested — SourceTrace

Target: OpenMinion 0.1.x (`openminion==0.1.24` pinned in
`requirements.txt`), Python 3.12. Live SDK runs executed 2 Dec 2026:
the SDK was installed from PyPI into the project venv and SourceTrace
ran end-to-end through `APIRuntime` with the echo provider twice
(session resume, `examples/sdk-run/`), then **with a real model in a
single process** (`examples/sdk-model-run/`): provider `openai`
pointed at a free OpenAI-compatible relay
(`deepseek-v4.1-flash-free`, local pacing proxy) — gather with real
tool calls, structured draft, verifier, published brief, exit 0.

| Block | How SourceTrace uses it | Status |
| --- | --- | --- |
| `Agent` facade | Gather, draft (`output_type=DraftBrief`), verifier, and publisher agents sharing one `APIRuntime` | **Executed live (echo + real model):** echo runs dispatched 7 gather turns + draft turn; model-backed run completed all four agents in one process (exit 0), see `examples/sdk-model-run/` |
| `@tool` + scopes | 4 read tools `@tool(min_scope="READ_ONLY", idempotent=True)`; 2 write tools bare `@tool(idempotent=False)` | **Executed live through SDK dispatch:** `list_sources`, `fetch_source`, `read_source_chunk`, `save_note` all ran via the runtime (trace call/result pairs); implementations also covered by 10 unit tests |
| Permissions / approvals | `approval_callback(tool_name, args, approval_id)` gates `save_note`/`write_brief`; `--approval ask|yes|no` | **Executed live:** `save_note` stopped for approval (`approval_id` recorded in trace) and ran after approval; read tools ran without a prompt |
| Sessions | `--session-id` reused across all agents; verifier passes `thread_id` from the draft result | **Executed live:** run 2 with the same session id + data dir resumed and reused source `S1` (same SHA-256, no duplicate) |
| Memory | Persistent evidence store (sources + notes JSON) searched via `search_memory`; survives restarts independently of the model | Executed: live fetch stored (8067 chars, SHA-256 `1b4a1d92…`), note saved through the SDK approval path, persistence unit tests pass |
| Structured output | `output_type=DraftBrief` (flat Pydantic shape) converted deterministically to `Brief`; citations re-validated in Python before any write | **Executed live with a real model:** valid flat JSON on the successful run (6 cited claims); nested `output_type=Brief` repeatedly failed first (prose replies, missing fields, a leaked `tool_calls` envelope) — see Findings 6–7 |
| Tools: fetch + paging | `fetch_source` returns a ≤1100-char summary; `read_source_chunk` pages 900-char chunks | **Executed live through SDK:** fetch of `docs-v2.cortensor.network/ecosystem/hackathon-5/` (status 200, 8067 chars), chunk `S1@0` paged 0–900/8067 |
| Diagnostics | `trace.jsonl` (call/result/decision/approval/error + SHA-256 + timing) rendered to `trace.html`; `result.metadata` recorded in `run-report.json` | **Executed live:** full trace + HTML + run reports for both SDK runs in `examples/sdk-run/` |
| Errors | `ProviderError` / `TurnTimeoutError` / `AgentOutputValidationError` caught, traced, mapped to exit code 3 | **Executed live:** structured-output failure under echo produced `error` trace record + `run-report.json` + exit 3 (no crash); provider/timeout paths wired per contract |
| Providers | echo (plumbing), openrouter free, zai `glm-4.7-flash`, ollama, cortensor-portal, and any OpenAI-compatible endpoint via `--provider openai --base-url` | **Executed live:** echo + OpenAI-compatible free relay (`deepseek-v4.1-flash-free`) end to end in one process; the OpenAI provider block's `base_url`/`model`/`timeout_seconds` are patched in the generated config |
| Delegation | Verifier as a second agent on the shared runtime/session (not the `subagent` primitive) | **Executed live (real model):** verifier re-checked all 6 claims against S1 — `OK 1`–`OK 5` plus a genuine `FIX 6`; multi-agent, not subagent handoff |

Not exercised: MCP, skills, schedules, `run_stream`, handoffs/`subagent`,
MemoryBundle portability, Gemma4 (needs team coordination).

## Bugs reported

1. **Blank `session_id` silently becomes a random session** —
   `Agent(session_id="  ")` generates a random id instead of failing, so a
   builder who reads the id from config/env silently loses session
   continuity. Filed as
   [openminion#930](https://github.com/openminion/openminion/issues/930)
   with a proposed fix; fix PR follows maintainer acknowledgement.
2. **`@tool` silently drops `*args`/`**kwargs`** — variadic parameters are
   filtered out of the generated args model, so the tool is offered to the
   model as zero-argument with no error at decoration or call time. Filed as
   [openminion#931](https://github.com/openminion/openminion/issues/931)
   with a proposed fix; fix PR follows maintainer acknowledgement.
3. **Structured-output failure raises `AgentOutputValidationError`**
   (corrected 2026-12-04) — when a reply fails `output_type` validation,
   `Agent.run` raises `AgentOutputValidationError`. Our first live run
   caught only `ProviderError`/`TurnTimeoutError` and crashed unhandled.
   We originally filed this as a missing facade export
   ([openminion#933](https://github.com/openminion/openminion/issues/933)),
   but maintainer triage plus our installed-artifact recheck show the
   exception **is** exported (`from openminion import
   AgentOutputValidationError` succeeds on 0.1.24; it is in
   `_LAZY_EXPORTS` and listed in `API_COMPATIBILITY.md`). We corrected
   the record on the issue and withdrew the export-gap claim; the
   residual feedback is discoverability at the failure point (lazy
   exports do not appear in `dir(openminion)`, and the docs do not state
   that same-turn tool side effects may already have happened).
4. **Echo/mock brain: `forced_tools` silently does nothing from natural
   prompts** — a turn with `forced_tools=["list_sources","fetch_source"]`
   completes without executing any tool; tools execute only via the
   undocumented tool-command convention `tool <name> <json-args>`
   (a bare value becomes `{"value": …}` → "Invalid tool arguments").
   Filed as
   [openminion#934](https://github.com/openminion/openminion/issues/934)
   with repro.

Full write-ups live in `sdk-feedback/`.

## Findings that shaped the design

1. **Tool-message clip (1200 chars).** Long tool results are clipped before
   the next model call, so `fetch_source` returns a short summary and the
   full text is paged with offsets. A naive "return the page" tool silently
   loses the tail of every long source.
2. **Echo tool execution needs the tool-command convention.** From a
   natural-language prompt, `forced_tools` does not execute tools under the
   echo/mock brain (turn completes, zero tool calls). Tools execute when
   the user input is `tool <name> <json-args>` — found in
   `modules/brain/adapters/llm/local.py`
   (`_mock_tool_command_from_user_input`), not in the public docs. The echo
   gather phase therefore issues explicit tool-command turns; real
   providers use natural-language turns. Model-selected tool use is only
   claimed for real-provider runs.
3. **Structured-output failure is an exception, not an error result.**
   `output_type` validation failure raises `AgentOutputValidationError`
   (facade-exported; import it and catch it explicitly). The gather/draft
   split exists partly because of this: gathered evidence and trace
   survive a draft failure, which is caught, traced, and reported with
   exit code 3.
4. **Mock-brain intermittency.** In the live echo runs, one turn replied
   "State machine error: RUNTIME_ERROR: LLM did not return structured
   output" after its tool had executed, and one tool-command turn echoed
   the command without executing. The trace (call/result pairs) is the
   ground truth for what actually ran — reply text alone would mislead.
5. **Approval is a real boundary.** Because write tools stop for
   `approval_callback`, the brief bytes can be validated deterministically
   before the human is asked, and a deny leaves the output directory clean.
   Observed live: the same `approval_id` recurred across both runs for the
   same tool+args, suggesting deterministic id derivation.
6. **`output_type` does not inject the schema into the prompt.** Coercion
   parses the reply text (recovering the first balanced JSON object), but
   nothing tells the model the shape. With only "return the structured
   output" in the instructions, a real model answered with a markdown
   brief and validation failed. The app must state the JSON contract in
   the drafter instructions itself. Corrective retries that feed the
   validation error back help, but are not sufficient alone.
7. **Nested structured schemas are fragile; flat shapes work.** With
   `output_type=Brief` (claims as nested objects) the same model
   produced, across attempts: prose, JSON missing `answer`, JSON missing
   `claims`, and once a leaked `{"tool_calls": [...]}` envelope as the
   reply. A flat `DraftBrief` (question/answer/claims-as-strings/
   unknowns — the shape the SDK's own structured-output example uses)
   validated cleanly. The app converts flat → nested deterministically
   and the citation validator still gates every claim.
8. **A drafter with read tools burns the turn budget.** Given
   `read_source_chunk`, the model re-paged the whole source before
   drafting; one draft turn ended with the brain's "Stopped" turn-budget
   message, another timed out at 600s. Giving the drafter no tools and
   the evidence excerpts inline made drafting a single fast turn.
   Gather keeps the tools; drafting is pure structured output.
9. **Gather can answer without fetching.** One run's gather turn
   completed with zero sources stored (the model replied from memory /
   a guardrail-style refusal) despite `forced_tools`. The app now
   checks the evidence store after gather and retries with a single
   explicit fetch action when it is empty. Slow free relays also need
   a generous turn timeout (1200s here) plus client-side pacing and
   503 retries — done in a local proxy in front of the relay, since
   the provider config has no pacing knob.
