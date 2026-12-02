"""Citation validation: a brief may only claim what its sources support.

The validator is deterministic Python, independent of the model. It checks
that every claim carries at least one citation id that resolves in the
evidence store, and that no citation points at a source that was never
fetched. A brief that fails validation is never written to disk.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .evidence import EvidenceStore


class Claim(BaseModel):
    text: str = Field(description="One factual claim, in one or two sentences.")
    citations: list[str] = Field(
        description="Citation ids like 'S1' that support this claim. At least one."
    )


class Brief(BaseModel):
    question: str
    answer: str = Field(description="Short answer to the question, 2-4 sentences.")
    claims: list[Claim] = Field(description="Evidence-backed claims behind the answer.")
    unknowns: list[str] = Field(
        default_factory=list,
        description="Things the fetched sources do not establish. Be explicit.",
    )


class CitationError(ValueError):
    pass


def validate_brief(brief: Brief, store: EvidenceStore) -> list[str]:
    """Return a list of validation problems; empty means the brief is sound."""
    problems: list[str] = []
    if not brief.claims:
        problems.append("brief has no claims")
    for index, claim in enumerate(brief.claims, start=1):
        if not claim.citations:
            problems.append(f"claim {index} has no citations: {claim.text[:80]!r}")
        for citation in claim.citations:
            if store.get(citation) is None:
                problems.append(
                    f"claim {index} cites unknown source {citation!r} "
                    f"(known: {sorted(store.sources)})"
                )
    return problems


def require_valid(brief: Brief, store: EvidenceStore) -> None:
    problems = validate_brief(brief, store)
    if problems:
        raise CitationError("; ".join(problems))


def render_markdown(brief: Brief, store: EvidenceStore) -> str:
    lines = [f"# Research brief", "", f"**Question:** {brief.question}", "", brief.answer, ""]
    lines.append("## Claims and sources")
    for claim in brief.claims:
        cites = " ".join(f"[{c.strip().strip('[]').upper()}]" for c in claim.citations)
        lines.append(f"- {claim.text} {cites}")
    if brief.unknowns:
        lines += ["", "## What the sources do not establish"]
        lines += [f"- {item}" for item in brief.unknowns]
    lines += ["", "## Sources"]
    cited = {c.strip().strip("[]").upper() for claim in brief.claims for c in claim.citations}
    for citation_id in sorted(cited):
        source = store.get(citation_id)
        if source is not None:
            lines.append(
                f"- [{source.citation_id}] {source.title} — {source.url} "
                f"(sha256 {source.sha256[:16]}…, {len(source.text)} chars)"
            )
    return "\n".join(lines) + "\n"
