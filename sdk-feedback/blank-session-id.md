# Bug: blank `session_id` silently becomes a random, non-resumable session

- **Component:** OpenMinion Python SDK, `src/openminion/api/agent.py`
- **Version:** 0.1.24 (source read at `main`, 2026-12-02)
- **Severity:** low-medium — silent loss of session continuity

## Summary

`Agent.__init__` normalizes the session id with
`(session_id or "").strip() or uuid4().hex`. An explicitly blank or
whitespace `session_id` — a realistic outcome when the id is read from
config or an environment variable — silently generates a random session
instead of failing. The builder believes they resumed a durable session;
they started a new one. Blank handling for `thread_id` is documented in
`API_COMPATIBILITY.md`; blank handling for `session_id` is not documented.

## Reproduction

```python
from openminion import Agent

agent = Agent(session_id="   ")
print(agent.session_id)  # random hex, no warning
```

Expected: `ValueError` for an explicitly blank `session_id` (while
`session_id=None` keeps generating an id), or documented blank semantics.

Actual: random session id, silently.

## Proposed fix

```diff
-        self.session_id = (session_id or "").strip() or uuid4().hex
+        if session_id is not None and not session_id.strip():
+            raise ValueError(
+                "session_id must be non-blank when provided; "
+                "pass None to generate a session id"
+            )
+        self.session_id = (session_id or "").strip() or uuid4().hex
```

Suggested test: `Agent(session_id="")` and `Agent(session_id="  ")` raise
`ValueError`; `Agent()` and `Agent(session_id="demo")` behave as before.

## Hackathon note

Prepared for the Cortensor Hackathon #5 bug bonus. Per the bonus rules,
the fix PR follows maintainer acknowledgement that the fix is in scope.
