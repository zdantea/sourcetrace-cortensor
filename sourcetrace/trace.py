"""Diagnostic trace: what the agent saw, decided, and called.

Every tool invocation is appended to ``trace.jsonl`` with timing and
content hashes (never raw secrets). A small static HTML viewer is rendered
from the same log so a judge can audit a run without reading JSON.
"""

from __future__ import annotations

import hashlib
import html
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def _hash(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass
class TraceEvent:
    kind: str  # "call" | "result" | "decision" | "approval" | "error"
    name: str
    detail: str = ""
    duration_ms: float | None = None
    content_sha256: str = ""
    at: float = field(default_factory=time.time)


class TraceRecorder:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.events: list[TraceEvent] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, kind: str, name: str, detail: str = "", duration_ms: float | None = None,
               content: Any = "") -> TraceEvent:
        event = TraceEvent(
            kind=kind,
            name=name,
            detail=detail[:500],
            duration_ms=duration_ms,
            content_sha256=_hash(content) if content != "" else "",
        )
        self.events.append(event)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(event)) + "\n")
        return event

    def timed(self, name: str):
        recorder = self

        class _Timer:
            def __enter__(self):
                self.start = time.time()
                recorder.record("call", name)
                return self

            def __exit__(self, exc_type, exc, tb):
                duration = (time.time() - self.start) * 1000
                if exc is not None:
                    recorder.record("error", name, f"{exc_type.__name__}: {exc}", duration)
                return False

        return _Timer()

    def render_html(self, out_path: str | Path, title: str = "SourceTrace run trace") -> Path:
        rows = []
        for event in self.events:
            when = time.strftime("%H:%M:%S", time.localtime(event.at))
            duration = f"{event.duration_ms:.0f} ms" if event.duration_ms is not None else ""
            rows.append(
                "<tr>"
                f"<td>{when}</td><td>{html.escape(event.kind)}</td>"
                f"<td><code>{html.escape(event.name)}</code></td>"
                f"<td>{html.escape(event.detail)}</td>"
                f"<td>{duration}</td><td><code>{html.escape(event.content_sha256)}</code></td>"
                "</tr>"
            )
        document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;color:#111}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:.4rem .6rem;text-align:left;vertical-align:top}}
th{{background:#f0f0f0}}code{{font-size:.85em}}</style></head>
<body><h1>{html.escape(title)}</h1>
<p>Each row is one recorded event: a tool <b>call</b>, its <b>result</b>, an
agent <b>decision</b>, an <b>approval</b>, or an <b>error</b>. Hashes let a
reviewer match a row to the exact bytes the agent saw.</p>
<table><thead><tr><th>Time</th><th>Kind</th><th>Name</th><th>Detail</th>
<th>Duration</th><th>Content SHA-256 (16)</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></body></html>
"""
        out = Path(out_path)
        out.write_text(document, encoding="utf-8")
        return out
