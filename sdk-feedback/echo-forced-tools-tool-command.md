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

```python
agent = Agent(instructions="Gather evidence.", tools=[fetch_source],
              forced_tools=["fetch_source"], provider="echo")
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
   the offline-testing docs, including the `{"value": …}` wrapping.
2. Preferably, make the mock brain honor `forced_tools` by emitting a
   tool call for the first forced tool (args from the tool-command
   payload when present), so `forced_tools` means the same thing offline
   as with a real provider.
3. When a tool executes but follow-up generation fails, surface the tool
   result in the reply envelope instead of a bare state-machine error.

Fix PR follows maintainer acknowledgement (hackathon bonus rules).
