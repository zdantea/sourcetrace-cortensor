# Structured-output failure raises `AgentOutputValidationError` (CORRECTED 2026-12-04)

> **Correction:** the original title/claim below ("public facade does not
> export") is wrong. On installed 0.1.24, `from openminion import
> AgentOutputValidationError` succeeds (lazy export, listed in
> `API_COMPATIBILITY.md`). Maintainer triage on openminion#933 prompted
> the recheck; the export-gap claim was withdrawn on the issue. The
> live-run failure itself (unhandled raise when catching only
> `ProviderError`/`TurnTimeoutError`) was real. Original text kept
> below for the record.

- **Component:** OpenMinion Python SDK, `src/openminion/api/agent.py`
- **Version:** 0.1.24 (installed from PyPI; reproduced live 2026-12-02)
- **Severity:** medium — unhandled crash on the most common structured-output failure mode

## Summary

When a model reply fails `output_type` validation, `Agent.run` raises
`AgentOutputValidationError` (defined in `openminion.api.agent`). The
public facade exports `Agent`, `tool`, `ProviderError`, and
`TurnTimeoutError` — not this exception. A builder who catches the
documented errors crashes unhandled the first time a model replies with
non-JSON (or schema-invalid JSON) to a structured-output agent.

## Reproduction

```python
from openminion import Agent, ProviderError, TurnTimeoutError
from pydantic import BaseModel

class Brief(BaseModel):
    answer: str

agent = Agent(instructions="Reply with a brief.", output_type=Brief,
              provider="echo")  # echo replies "openminion: <prompt>"
try:
    agent.run("Question: hi")
except (ProviderError, TurnTimeoutError):
    print("handled")
# AgentOutputValidationError propagates unhandled:
# "Reply did not validate against Brief: Invalid JSON ..."
```

Observed live in our hackathon run: first execution crashed with a
traceback and produced no run report; after importing the exception from
`openminion.api.agent` defensively, the same run degrades gracefully
(traced error, exit code 3). Evidence: `examples/sdk-run/` in
https://github.com/zdantea/sourcetrace-cortensor.

Expected: every exception `Agent.run` can raise on the happy path is
importable from the public facade and named in `API_COMPATIBILITY.md`.

Actual: `AgentOutputValidationError` requires importing
`openminion.api.agent` internals; docs do not name it.

## Proposed fix

1. Export `AgentOutputValidationError` from `openminion/__init__.py`
   (next to `ProviderError`/`TurnTimeoutError`).
2. Document it in `API_COMPATIBILITY.md` under `Agent.run` errors,
   including that `output_type` coercion failures raise it and that tool
   side effects from the same turn may already have happened.

Fix PR follows maintainer acknowledgement (hackathon bonus rules).
