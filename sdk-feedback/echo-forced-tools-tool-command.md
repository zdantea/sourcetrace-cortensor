# Feedback: echo/mock brain — `forced_tools` silently no-ops from natural prompts; tool execution needs an undocumented tool-command syntax

- **Component:** OpenMinion Python SDK, `src/openminion/modules/brain/adapters/llm/local.py`
- **Version:** 0.1.24 (installed from PyPI; reproduced live 2026-12-02)
- **Severity:** low-medium — offline tool testing silently does nothing

## Summary

With the echo provider, an `Agent` turn that sets
`forced_tools=["list_sources", "fetch_source"]` and a natural-language
prompt completes normally but executes **zero tools**. The mock brain
executes a tool only when the user input matches its tool-command
convention, `tool <name> <json-args>` (`_mock_tool_command_from_user_input`).
This convention appears nowhere in the quickstart or
`API_COMPATIBILITY.md`; we found it by reading SDK source after our first
live run produced no tool calls.

## Reproduction

Supported path (corrected 2026-12-04 after maintainer triage on
openminion#934; `Agent(provider="echo")` is not a valid constructor
form and raises `TypeError`): create the runtime home with
`python -m openminion config init --provider echo`, build
`APIRuntime.from_config_path(...)`, then
`Agent(runtime=runtime, tools=[...], forced_tools=[...])`.
Verified 2026-12-04: natural prompt → `tool_calls_count: 0`, zero
executions; tool-command turn → `tool_calls_count: 1`, tool executed.
`forced_tools` is forwarded to the brain service; the echo brain emits
no tool decision from natural text.

```python
agent.run("Fetch https://example.com and summarize.")
# Turn completes; fetch_source never runs. No warning.

agent.run("tool fetch_source https://example.com")
# "Invalid tool arguments" — bare value is wrapped as {"value": ...}

agent.run('tool fetch_source {"url": "https://example.com"}')
# Tool executes. This is the only form that works offline.
```

Two related quirks from the same live runs (evidence in
`examples/sdk-run/` of https://github.com/zdantea/sourcetrace-cortensor):

- One turn replied `State machine error: RUNTIME_ERROR: LLM did not
  return structured output` **after** its tool had executed.
- One tool-command turn echoed the command text back without executing
  the tool. Reply text is therefore not a reliable signal of tool
  execution under the mock brain.

Expected: `forced_tools` either executes under the mock brain or the
docs state the tool-command convention for offline testing.

Actual: silent no-op; undocumented syntax required.

## Proposed fix

1. Document the tool-command convention (`tool <name> <json-args>`) in
   the offline-testing docs, including the `{"value": …}` wrapping, and
   state that under echo `forced_tools` exposes permitted tools without
   causing execution from natural prompts.
2. (Withdrawn 2026-12-04: first-tool/argument-guessing fallback and
   follow-up-as-completion rewrite — maintainer declined both.)

Fix PR follows maintainer acknowledgement (hackathon bonus rules).
