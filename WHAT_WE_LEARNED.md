# What We Learned — SourceTrace

## What worked

- **The public facade is enough.** `Agent`, `@tool`, `output_type`,
  `approval_callback`, `session_id`/`thread_id`, `ProviderError`, and
  `TurnTimeoutError` cover a complete research workflow without touching
  `openminion.modules.*` internals. The compatibility doc matches the
  starter examples, which made the integration predictable.
- **Read/write tool classification is honest.** Declaring
  `min_scope="READ_ONLY"` really is the difference between "runs now" and
  "asks first", so the safety story of the app is visible in the tool
  declarations, not buried in prompts.
- **Structured output + deterministic validation compose well.** The model
  proposes a `Brief`; Python disposes. Citation checking outside the model
  is what turns "please cite sources" into an enforceable property.

## Friction and bugs

### 1. `@tool` silently drops `*args` / `**kwargs` parameters

`_exposed_parameters` in `src/openminion/tools/decorator.py` filters out
`VAR_POSITIONAL` and `VAR_KEYWORD` parameters without any error. A tool
written as `def search(*terms: str)` decorates successfully, becomes a
zero-argument tool in the args model, and the handler calls it with no
arguments. The failure is silent: the model can never pass the variadic
arguments, and nothing tells the builder why.

Expected: decoration fails loudly (or variadics are supported), because the
function's contract cannot be represented. Actual: silent signature loss.

Repro and proposed fix: `sdk-feedback/tool-variadic-params.md`. The fix
raises `TypeError` at decoration time naming the offending parameters,
which matches how unresolved annotations already fail in the same module.

### 2. Blank `session_id` silently becomes a random session

`Agent.__init__` does `(session_id or "").strip() or uuid4().hex`. Passing
`session_id=""` or whitespace — easy to do when the id comes from config or
an environment variable — silently starts a fresh, non-resumable session
instead of failing or using a documented default. For a runtime whose
selling point is durable, resumable sessions, a typo should not quietly
discard continuity. `thread_id` blank handling is documented ("omitted or
blank, the request is unchanged"); `session_id` blank handling is not
documented in `API_COMPATIBILITY.md`.

Repro and proposed fix: `sdk-feedback/blank-session-id.md`. The fix raises
`ValueError` for an explicitly blank `session_id` while keeping the
`None` → generated-id behavior.

### 3. Tool-result clipping is invisible at the tool boundary

The 1200-character clip on tool messages is only discoverable by reading
runtime constants or by watching a long result lose its tail. A builder
returning a full document gets a silently truncated view for the model.
Actionable improvement: surface the limit in the `@tool` docs and/or mark
clipped results with a structured flag the model (and the builder's logs)
can see, the way `file.read` already reports truncation metadata.

### 4. Provider setup has two vocabularies

`config init --provider` accepts a short list (echo, openai, anthropic,
claude, openrouter, cerebras, groq, ollama, cortensor), while `setup`
accepts presets such as `zai` and `cortensor-portal`. A builder following
the quickstart's `config init` pattern for a preset provider hits a dead
end with no pointer to `setup`. One catalog command already exists
(`setup --list-providers`); `config init` could name it in its error.

### 5. Structured-output failure raises `AgentOutputValidationError` — catch it explicitly (corrected)

Found by running the SDK live (2 Dec 2026): when a reply fails
`output_type` validation, `Agent.run` raises `AgentOutputValidationError`.
Our first live run caught only `ProviderError`/`TurnTimeoutError` and
crashed unhandled, losing the run report. The fix on our side was to
catch the exception explicitly, split the researcher into gather → draft
so evidence survives a draft failure, and map the failure to a traced
error + exit code 3.

Correction (2026-12-04, after maintainer triage on openminion#933): we
originally claimed the facade does not export this exception. That was
wrong — `from openminion import AgentOutputValidationError` succeeds on
installed 0.1.24 (lazy export in `openminion/__init__.py`, listed in
`API_COMPATIBILITY.md`, used by the SDK's own examples). We withdrew the
export-gap claim on the issue. The honest residual lesson is
discoverability: lazy exports do not show up in `dir(openminion)`, and
nothing at the failure point tells a new builder that same-turn tool
side effects may already have happened — hence the gather/draft split.

Repro: `examples/sdk-run/console-run1.log` (first run) vs the fixed run
(exit 3, `run-report.json` + trace written).

### 6. Echo/mock brain: `forced_tools` is a silent no-op from natural prompts

Also found live: a turn with `forced_tools=["list_sources",
"fetch_source"]` and a natural-language prompt completes with zero tool
executions under the echo provider. Tools execute only when the user
input matches the mock brain's tool-command convention,
`tool <name> <json-args>` (`_mock_tool_command_from_user_input` in
`modules/brain/adapters/llm/local.py`). A bare argument
(`tool fetch_source https://…`) is wrapped as `{"value": …}` and fails
args validation with "Invalid tool arguments". The convention is
discoverable only by reading SDK source; neither the quickstart nor
`API_COMPATIBILITY.md` mentions it. Two further quirks from the same runs:
one turn answered "State machine error: RUNTIME_ERROR: LLM did not return
structured output" after its tool had executed, and one tool-command turn
echoed the command text without executing — reply text is not a reliable
signal of tool execution; the trace is.

Expected: the offline provider either honors `forced_tools` or the docs
state the tool-command convention for offline testing. Actual: silent
no-op, then an undocumented syntax is required.

## Suggestions, in priority order

1. Fail loudly on unrepresentable tool signatures (variadics) and blank
   session ids — silent loss is the worst failure mode for an SDK.
2. Name every exception `Agent.run` can raise at the structured-output
   docs point (including that same-turn tool side effects may already
   have happened); `AgentOutputValidationError` is already exported.
3. Document and expose the tool-message clip at the `@tool` boundary.
4. Document the offline tool-command convention (or make `forced_tools`
   execute under the mock brain), so builders can test tool dispatch
   without reading SDK source or spending quota.
5. Unify provider naming between `config init` and `setup`, or cross-link
   the error messages.
6. Inject the `output_type` JSON schema into the prompt (or document
   that the app must): today a model that is never shown the shape
   answers in prose and validation fails with no hint why.
7. Make structured-output coercion robust to nested schemas, or
   document the flat-shape guidance the SDK's own example follows —
   nested objects produced missing fields and a leaked `tool_calls`
   envelope in our live runs.
8. Add a pacing/retry knob for slow free relays (or document the
   proxy pattern): turn timeouts, not model quality, killed two runs.

## Honest scope note

The SDK was installed and run live in this workspace (2 Dec 2026):
runtime boot, tool dispatch (fetch/chunk/note/list), the approval path,
session resume across two runs, and the structured-output error path
all executed through OpenMinion itself — evidence in
`examples/sdk-run/`. The full model-backed run in a single SDK process
is recorded in `examples/sdk-model-run/`: a free OpenAI-compatible
relay model (`deepseek-v4.1-flash-free`, reached through a local pacing
proxy because the provider config has no pacing knob) gathered
evidence with real tool calls, produced a valid structured brief,
passed a verifier agent (which caught one genuinely incomplete claim),
and published through the approval-gated write tool — exit 0. Five
earlier attempts failed for reasons documented in
`BUILDING_BLOCKS.md` (findings 6–9); the fixes are in the code, not
hidden. The echo provider still cannot produce a valid structured
brief. Portal/Gemma4 were not available; no claim is made about Portal
latency or reliability.
