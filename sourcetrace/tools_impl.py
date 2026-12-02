"""Tool implementations, kept SDK-free so they can be unit-tested directly.

``agent_app`` wraps these functions with OpenMinion's ``@tool`` decorator.
Read tools are pure lookups; write tools mutate the evidence store or the
output directory and are the ones the approval policy must confirm.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .citations import Brief, render_markdown, require_valid
from .evidence import EvidenceStore, fetch_url
from .trace import TraceRecorder


class ToolBox:
    def __init__(self, store: EvidenceStore, trace: TraceRecorder, out_dir: Path) -> None:
        self.store = store
        self.trace = trace
        self.out_dir = out_dir

    # -- read-only tools -------------------------------------------------
    def fetch_source(self, url: str) -> str:
        """Fetch one public URL and store it as a citable source."""
        start = time.time()
        self.trace.record("call", "fetch_source", url)
        try:
            title, text, status = fetch_url(url)
        except Exception as exc:  # network errors are data, not crashes
            self.trace.record("error", "fetch_source", f"{type(exc).__name__}: {exc}",
                              (time.time() - start) * 1000)
            return f"ERROR fetching {url}: {type(exc).__name__}: {exc}"
        if len(text) < 40:
            self.trace.record("result", "fetch_source", "too little text extracted",
                              (time.time() - start) * 1000, text)
            return f"ERROR: extracted only {len(text)} chars from {url}; try another source."
        source = self.store.add_source(url, title, text, status)
        self.trace.record("result", "fetch_source",
                          f"[{source.citation_id}] {source.title} status={status}",
                          (time.time() - start) * 1000, text)
        return source.summary()

    def read_source_chunk(self, citation_id: str, offset: int = 0) -> str:
        """Read the next chunk of a stored source by citation id."""
        start = time.time()
        self.trace.record("call", "read_source_chunk", f"{citation_id}@{offset}")
        result = self.store.chunk(citation_id, offset)
        self.trace.record("result", "read_source_chunk", result[:120],
                          (time.time() - start) * 1000, result)
        return result

    def search_memory(self, query: str) -> str:
        """Search sources and notes saved by earlier runs (persistent memory)."""
        start = time.time()
        self.trace.record("call", "search_memory", query)
        result = self.store.search(query)
        self.trace.record("result", "search_memory", result[:120],
                          (time.time() - start) * 1000, result)
        return result

    def list_sources(self) -> str:
        """List every source currently stored, with citation ids."""
        self.trace.record("call", "list_sources")
        return self.store.list_sources()

    # -- write tools (approval-gated by the SDK policy) ------------------
    def save_note(self, topic: str, text: str, citations: str = "") -> str:
        """Save a research note to persistent memory. citations: 'S1,S2'."""
        start = time.time()
        ids = [c.strip() for c in citations.split(",") if c.strip()]
        self.trace.record("call", "save_note", f"{topic} cites={ids}")
        unknown = [c for c in ids if self.store.get(c) is None]
        if unknown:
            self.trace.record("error", "save_note", f"unknown citations {unknown}",
                              (time.time() - start) * 1000)
            return f"ERROR: unknown citations {unknown}. Fetch those sources first."
        self.store.add_note(topic, text, ids)
        self.trace.record("result", "save_note", f"saved note {topic!r}",
                          (time.time() - start) * 1000, text)
        return f"Saved note on {topic!r} citing {ids or 'no sources'}."

    def write_brief(self, brief_json: str) -> str:
        """Validate a brief JSON and write brief.md + brief.json to the output dir."""
        start = time.time()
        self.trace.record("call", "write_brief")
        try:
            brief = Brief.model_validate(json.loads(brief_json))
            require_valid(brief, self.store)
        except Exception as exc:
            self.trace.record("error", "write_brief", f"{type(exc).__name__}: {exc}",
                              (time.time() - start) * 1000)
            return f"ERROR: brief rejected: {exc}"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        markdown = render_markdown(brief, self.store)
        (self.out_dir / "brief.md").write_text(markdown, encoding="utf-8")
        (self.out_dir / "brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
        self.trace.record("decision", "write_brief",
                          f"validated {len(brief.claims)} claims; wrote brief.md",
                          (time.time() - start) * 1000, markdown)
        return f"Wrote {self.out_dir / 'brief.md'} with {len(brief.claims)} cited claims."
