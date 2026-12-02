# Building Blocks Tested — SourceTrace

Target: OpenMinion 0.1.x (`openminion==0.1.24` pinned in
`requirements.txt`), Python 3.12. Live SDK runs executed 2 Dec 2026
(`examples/sdk-run/`): the SDK was installed from PyPI into the project
venv and SourceTrace ran end-to-end through `APIRuntime` with the echo
provider — twice, to prove session resume. Status column distinguishes
what ran live through the SDK from what is wired for real providers.

| Block | How SourceTrace uses it | Status |
| --- | --- | --- |
| `Agent` facade | Gather, draft (`output_type=Brief`), verifier, and publisher agents sharing one `APIRuntime` | **Executed live (echo):** runtime boot (106 tools loaded, storage migrations), 7 gather turns + draft turn dispatched through the gateway; see `examples/sdk-run/console-run1.log` |
| `@tool` + scopes | 4 read tools `@tool(min_scope="READ_ONLY", idempotent=True)`; 2 write tools bare `@tool(idempotent=False)` | **Executed live through SDK dispatch:** `list_sources`, `fetch_source`, `read_source_chunk`, `save_note` all ran via the runtime (trace call/result pairs); implementations also covered by 10 unit tests |
| Permissions / approvals | `approval_callback(tool_name, args, approval_id)` gates `save_note`/`write_brief`; `--approval ask|yes|no` | **Executed live:** `save_note` stopped for approval (`approval_id` recorded in trace) and ran after approval; read tools ran without a prompt |
| Sessions | `--session-id` reused across all agents; verifier passes `thread_id` from the draft result | **Executed live:** run 2 with the same session id + data dir resumed and reused source `S1` (same SHA-256, no duplicate) |
| Memory | Persistent evidence store (sources + notes JSON) searched via `search_memory`; survives restarts independently of the model | Executed: live fetch stored (8067 chars, SHA-256 `1b4a1d92…`), note saved through the SDK approval path, persistence unit tests pass |
| Structured output | `output_type=Brief` (Pydantic); deterministic re-validation of citations in Python before any write | Executed at tool level (valid brief renders, invented `S99` rejected); **live draft turn under echo fails validation** — caught, traced, reported (see Findings) |
| Tools: fetch + paging | `fetch_source` returns a ≤1100-char summary; `read_source_chunk` pages 900-char chunks | **Executed live through SDK:** fetch of `docs-v2.cortensor.network/ecosystem/hackathon-5/` (status 200, 8067 chars), chunk `S1@0` paged 0–900/8067 |
| Diagnostics | `trace.jsonl` (call/result/decision/approval/error + SHA-256 + timing) rendered to `trace.html`; `result.metadata` recorded in `run-report.json` | **Executed live:** full trace + HTML + run reports for both SDK runs in `examples/sdk-run/` |
| Errors | `ProviderError` / `TurnTimeoutError` / `AgentOutputValidationError` caught, traced, mapped to exit code 3 | **Executed live:** structured-output failure under echo produced `error` trace record + `run-report.json` + exit 3 (no crash); provider/timeout paths wired per contract |
| Providers | echo (plumbing), openrouter free, zai `glm-4.7-flash`, ollama, cortensor-portal via `config init`/`setup` | Echo executed live; real-provider paths wired + documented. No free provider key was available to inject in this workspace, so the model-backed draft/verifier evidence is the workflow run in `examples/model-run/` (same tool implementations, real model) |
| Delegation | Verifier as a second agent on the shared runtime/session (not the `subagent` primitive) | Wired; runs after a valid draft (real-provider path); documented honestly as multi-agent, not subagent handoff |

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
3. **Structured-output failure raises a non-facade exception** — when a
   reply fails `output_type` validation, `Agent.run` raises
   `AgentOutputValidationError`, which is not exported by the public
   facade (`Agent`, `tool`, `ProviderError`, `TurnTimeoutError`). A builder
   catching only the documented errors crashes unhandled (we did, on the
   first live run). Filed as
   [openminion#933](https://github.com/openminion/openminion/issues/933)
   with repro from our run; fix PR follows maintainer acknowledgement.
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
   (not facade-exported). The gather/draft split exists partly because of
   this: gathered evidence and trace survive a draft failure, which is
   caught, traced, and reported with exit code 3.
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
