# Bug: `@tool` silently drops `*args` / `**kwargs` parameters

- **Component:** OpenMinion Python SDK, `src/openminion/tools/decorator.py`
- **Version:** 0.1.24 (source read at `main`, 2026-12-02)
- **Severity:** medium — silent contract loss; no error at decoration or call time

## Summary

`_exposed_parameters()` filters out `VAR_POSITIONAL` and `VAR_KEYWORD`
parameters. A function using variadics decorates successfully, but the
generated args model contains none of those parameters, so the model can
never supply them and the handler invokes the function without them.

## Reproduction

```python
from openminion import tool

@tool(min_scope="READ_ONLY", idempotent=True)
def search_terms(*terms: str) -> str:
    """Search for terms."""
    return f"searched {terms}"

print(search_terms.tool_args_model.model_fields)  # {} — terms vanished
```

Expected: decoration raises `TypeError` explaining that variadic parameters
cannot be represented in the args model (or variadics are supported).

Actual: decoration succeeds; `tool_args_model` has no fields; the tool is
offered to the model as a zero-argument tool.

## Root cause (source)

```python
def _exposed_parameters(signature):
    return {
        name: param
        for name, param in signature.parameters.items()
        if name not in ("self", "cls")
        and param.kind not in (inspect.Parameter.VAR_POSITIONAL,
                               inspect.Parameter.VAR_KEYWORD)
    }
```

`_handler` then calls `func(*positional, **keywords)` built only from
`args_model.model_fields`, so variadic values can never arrive.

## Proposed fix

Fail at decoration time, consistent with how unresolvable annotations
already raise `TypeError` in the same module:

```diff
 def _exposed_parameters(signature: inspect.Signature) -> dict[str, inspect.Parameter]:
     """Parameters surfaced in the args model: no self/cls and no variadics."""
+    variadic = [
+        name
+        for name, param in signature.parameters.items()
+        if param.kind
+        in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
+    ]
+    if variadic:
+        raise TypeError(
+            "@tool cannot represent variadic parameters "
+            f"{variadic!r} in the args model; declare explicit parameters instead."
+        )
     return {
         name: param
         for name, param in signature.parameters.items()
         if name not in ("self", "cls")
-        and param.kind
-        not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
     }
```

Suggested test: decorating a `*args` and a `**kwargs` function raises
`TypeError` naming the parameter; existing explicit-parameter tools are
unaffected.

## Hackathon note

Prepared for the Cortensor Hackathon #5 bug bonus. Per the bonus rules,
the fix PR follows maintainer acknowledgement that the fix is in scope.
