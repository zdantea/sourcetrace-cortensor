# Building Blocks Tested — SourceTrace

Target: OpenMinion 0.1.x (`openminion==0.1.24` pinned in
`requirements.txt`), Python 3.12.3. Status column distinguishes what this
workspace executed directly from what is wired and awaiting the recorded
model-backed run; nothing below claims a live SDK run that did not happen.

| Block | How SourceTrace uses it | Status |
| --- | --- | --- |
| `Agent` facade | Researcher (`output_type=Brief`), verifier, and publisher agents sharing one `APIRuntime`, `with`-style cleanup via runtime ownership | Wired in `agent_app.py`; API verified against `API_COMPATIBILITY.md` + starter examples |
| `@tool` + scopes | 4 read tools `@tool(min_scope="READ_ONLY", idempotent=True)`; 2 write tools bare `@tool(idempotent=False)` | Tool implementations executed directly in self-test + 10 unit tests |
| Permissions / approvals | `approval_callback(tool_name, args, approval_id)` gates `save_note`/`write_brief`; `--approval ask|yes|no` | Callback wired; deny path covered at tool level (invalid brief writes nothing) |
| Sessions | `--session-id` reused across researcher/verifier/publisher; verifier passes `thread_id` from the researcher result | Wired; evidence store persistence proven across processes by unit test |
| Memory | Persistent evidence store (sources + notes JSON) searched via `search_memory`; survives restarts independently of the model | Executed: persistence + search unit tests pass; live fetch of the Cortensor docs page stored and searched |
| Structured output | `output_type=Brief` (Pydantic); deterministic re-validation of citations in Python before any write | Executed: valid brief renders, invented `S99` citation rejected |
| Tools: fetch + paging | `fetch_source` returns a ≤1100-char summary; `read_source_chunk` pages 900-char chunks | Executed live against `docs-v2.cortensor.network/ecosystem/hackathon-5/` (8067 chars stored) |
| Diagnostics | `trace.jsonl` (call/result/decision/approval/error + SHA-256 + timing) rendered to `trace.html`; `result.metadata` (provider/model/llm_calls_count) recorded in `run-report.json` | Executed in self-test; trace files produced |
| Errors | `ProviderError` / `TurnTimeoutError` caught, traced, mapped to exit code 3 | Wired per documented contract |
| Providers | echo (plumbing), openrouter free, zai `glm-4.7-flash`, ollama, cortensor-portal via `config init`/`setup` | Config paths documented; Portal optional per rules |
| Delegation | Verifier as a second agent on the shared runtime/session (not the `subagent` primitive) | Wired; documented honestly as multi-agent, not subagent handoff |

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

Full write-ups live in `sdk-feedback/`.

## Findings that shaped the design

1. **Tool-message clip (1200 chars).** Long tool results are clipped before
   the next model call, so `fetch_source` returns a short summary and the
   full text is paged with offsets. A naive "return the page" tool silently
   loses the tail of every long source.
2. **Echo cannot select tools.** The echo provider exercises plumbing only,
   so the offline path is an explicit self-test of the tool implementations,
   labeled as such everywhere. Model-selected tool use is only claimed for
   real-provider runs.
3. **Approval is a real boundary.** Because write tools stop for
   `approval_callback`, the brief bytes can be validated deterministically
   before the human is asked, and a deny leaves the output directory clean.
