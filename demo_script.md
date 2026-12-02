# Demo script (1–5 minutes) — SourceTrace

Narration is on-screen text; each scene shows real terminal output from
this repository. Total runtime ≈ 90 seconds.

1. **Title (0:00–0:08)** — "SourceTrace: a research agent that may only
   claim what its sources support. Built on OpenMinion 0.1 for Cortensor
   Hackathon #5."
2. **Self-test (0:08–0:30)** — Run
   `python -m sourcetrace.cli --self-test`. Show fixture sources stored as
   S1/S2 with SHA-256, chunk paging, memory search, and a saved note.
3. **Citation gate (0:30–0:50)** — Show "invented citation correctly
   rejected: True" and the validated brief with [S1]/[S2] citations plus an
   explicit "what the sources do not establish" section.
4. **Live fetch (0:50–1:10)** — Fetch the real Cortensor Hackathon #5 docs
   page through `fetch_source`: 8067 chars stored, searched, and paged in
   900-char chunks under the tool-message clip.
5. **Trace viewer (1:10–1:25)** — Show `trace.html`: every call, result,
   decision, and approval with timing and content hashes.
6. **Real model run (1:25–1:35)** — Show the command:
   `python -m sourcetrace.cli --provider zai --approval ask`. Explain:
   researcher agent → verifier agent → human approval → brief.md. Same
   tools, same validator; only the provider changes.
7. **Close (1:35–1:45)** — "The model can be wrong. It cannot be uncited.
   Building blocks, lessons, and two reproducible SDK bug reports are in
   the repo."
