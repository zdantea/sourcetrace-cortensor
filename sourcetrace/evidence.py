"""Persistent evidence store for SourceTrace.

Every fetched source is stored once, content-addressed by SHA-256, with a
stable citation id (``S1``, ``S2``, ...). The store is plain JSON on disk so
a later process (or a resumed OpenMinion session) can keep citing sources
fetched in an earlier run. No network access happens in this module except
through :func:`fetch_url`, which is deliberately small and explicit.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path

# OpenMinion clips tool-result strings before the next model call
# (TOOL_MESSAGE_STRING_LIMIT = 1200 in 0.1.24). Tool results therefore stay
# well under that budget; full text lives in the store and is paged back
# through chunk reads.
TOOL_RESULT_BUDGET = 1100
CHUNK_SIZE = 900


@dataclass
class Source:
    citation_id: str
    url: str
    title: str
    text: str
    sha256: str
    fetched_at: float
    status: int = 200

    def summary(self) -> str:
        """Short, model-facing summary that fits the tool-result budget."""
        snippet = self.text[:600].replace("\n", " ")
        return (
            f"[{self.citation_id}] {self.title} <{self.url}> "
            f"sha256={self.sha256[:12]} chars={len(self.text)}\n{snippet}"
        )[:TOOL_RESULT_BUDGET]


@dataclass
class Note:
    topic: str
    text: str
    citations: list[str] = field(default_factory=list)
    created_at: float = 0.0


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self.title_parts: list[str] = []
        self._in_title = False
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title_parts.append(text)
        else:
            self.parts.append(text)


def extract_text(raw: bytes, content_type: str = "") -> tuple[str, str]:
    """Return (title, plain_text) for HTML or plain-text payloads."""
    decoded = raw.decode("utf-8", errors="replace")
    if "html" in content_type or "<html" in decoded[:500].lower():
        parser = _TextExtractor()
        parser.feed(decoded)
        title = " ".join(parser.title_parts).strip() or "Untitled"
        text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
        return title, text
    first_line = decoded.strip().splitlines()[0][:120] if decoded.strip() else "Untitled"
    return first_line, re.sub(r"\s+", " ", decoded).strip()


def fetch_url(url: str, *, timeout: float = 20.0) -> tuple[str, str, int]:
    """Fetch one URL. Returns (title, text, http_status)."""
    request = urllib.request.Request(
        url, headers={"User-Agent": "SourceTrace/0.1 (+hackathon research agent)"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_000)
        title, text = extract_text(raw, response.headers.get_content_type())
        return title, text, int(response.status)


class EvidenceStore:
    """JSON-backed store of sources and notes, keyed by citation id."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.sources: dict[str, Source] = {}
        self.notes: list[Note] = []
        self._by_url: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        for raw in data.get("sources", []):
            source = Source(**raw)
            self.sources[source.citation_id] = source
            self._by_url[source.url] = source.citation_id
        self.notes = [Note(**raw) for raw in data.get("notes", [])]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "sources": [asdict(s) for s in self.sources.values()],
            "notes": [asdict(n) for n in self.notes],
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def add_source(self, url: str, title: str, text: str, status: int = 200) -> Source:
        """Add a source, or return the existing one for the same URL+content."""
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing_id = self._by_url.get(url)
        if existing_id and self.sources[existing_id].sha256 == digest:
            return self.sources[existing_id]
        citation_id = f"S{len(self.sources) + 1}"
        source = Source(
            citation_id=citation_id,
            url=url,
            title=title or "Untitled",
            text=text,
            sha256=digest,
            fetched_at=time.time(),
            status=status,
        )
        self.sources[citation_id] = source
        self._by_url[url] = citation_id
        self.save()
        return source

    def get(self, citation_id: str) -> Source | None:
        return self.sources.get(citation_id.strip().strip("[]").upper())

    def chunk(self, citation_id: str, offset: int = 0) -> str:
        source = self.get(citation_id)
        if source is None:
            return f"ERROR: unknown citation {citation_id!r}. Known: {sorted(self.sources)}"
        offset = max(0, offset)
        piece = source.text[offset : offset + CHUNK_SIZE]
        end = offset + len(piece)
        more = f" next_offset={end}" if end < len(source.text) else " (end)"
        return f"[{source.citation_id}] chars {offset}-{end}/{len(source.text)}{more}\n{piece}"

    def add_note(self, topic: str, text: str, citations: list[str]) -> Note:
        note = Note(topic=topic, text=text, citations=list(citations), created_at=time.time())
        self.notes.append(note)
        self.save()
        return note

    def search(self, query: str) -> str:
        """Keyword search over stored sources and notes (persistent memory)."""
        terms = [t.lower() for t in re.split(r"\W+", query) if len(t) > 2]
        if not terms:
            return "ERROR: query needs at least one word longer than 2 characters."
        hits: list[str] = []
        for source in self.sources.values():
            haystack = f"{source.title} {source.text}".lower()
            score = sum(haystack.count(term) for term in terms)
            if score:
                hits.append(f"[{source.citation_id}] score={score} {source.title} <{source.url}>")
        for note in self.notes:
            haystack = f"{note.topic} {note.text}".lower()
            if any(term in haystack for term in terms):
                cites = ",".join(note.citations) or "none"
                hits.append(f"[note:{note.topic}] citations={cites} {note.text[:160]}")
        if not hits:
            return f"No memory hits for {query!r}. Sources stored: {len(self.sources)}."
        return "\n".join(hits)[:TOOL_RESULT_BUDGET]

    def list_sources(self) -> str:
        if not self.sources:
            return "No sources stored yet. Fetch a URL first."
        lines = [
            f"[{s.citation_id}] {s.title} <{s.url}> chars={len(s.text)} sha256={s.sha256[:12]}"
            for s in self.sources.values()
        ]
        return "\n".join(lines)[:TOOL_RESULT_BUDGET]
