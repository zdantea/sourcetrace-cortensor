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

## Suggestions, in priority order

1. Fail loudly on unrepresentable tool signatures (variadics) and blank
   session ids — silent loss is the worst failure mode for an SDK.
2. Document and expose the tool-message clip at the `@tool` boundary.
3. Ship one canonical "offline test provider" that can emit tool calls, so
   builders can test model-selected tool use without patching EchoProvider
   internals or spending quota.
4. Unify provider naming between `config init` and `setup`, or cross-link
   the error messages.

## Honest scope note

The recorded demo in this submission shows the self-test, a live fetch, and
the trace viewer. The model-backed researcher/verifier run is wired and
documented; Portal/Gemma4 were not available to this workspace, and no
claim is made about Portal latency or reliability.
