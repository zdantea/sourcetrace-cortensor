"""OpenMinion integration: gather, draft, verify, publish — one runtime.

Researcher gather turn(s): fetch sources and search persistent memory through
SDK tools. Draft turn: a second agent turn returns the structured
:class:`~sourcetrace.citations.Brief` (``output_type``) from the gathered
evidence. Verifier agent: re-checks the brief against the evidence store on
the same session/thread, then the human-approved ``write_brief`` tool writes
the files. Read tools declare ``READ_ONLY`` so the default policy runs them
without a prompt; write tools go through ``approval_callback``.

Provider selection is explicit and free-first: ``echo`` (offline plumbing
only), ``openrouter`` (free models), ``zai`` with ``glm-4.7-flash`` (free),
``ollama`` (local), and ``cortensor-portal`` (hosted Cortensor path, optional
per the hackathon rules). No paid model is ever selected implicitly.

Echo note (found by running SDK 0.1.24): the local/mock brain does not
execute ``forced_tools`` from a natural-language prompt; it executes tools
when the user input uses its tool-command convention
``tool <name> <json-args>``. The echo gather phase therefore issues explicit
tool-command turns, which is how the SDK's offline brain is designed to be
driven. Echo still cannot produce a valid structured ``Brief`` — the draft
turn fails output validation, the failure is caught, traced, and reported
(exit code 3) instead of crashing. Real providers use natural-language
gather + draft turns throughout.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel

from .citations import Brief, CitationError, Claim, require_valid
from .evidence import EvidenceStore
from .tools_impl import ToolBox
from .trace import TraceRecorder

FREE_MODELS = {
    "openrouter": "nvidia/nemotron-3-ultra-550b-a55b:free",
    "zai": "glm-4.7-flash",
    "ollama": "llama3.1",
    "cortensor-portal": None,  # Portal chooses the hosted model.
    # Any OpenAI-compatible endpoint (e.g. a free relay) via --base-url;
    # the model must be named explicitly with --model.
    "openai": None,
}

RESEARCHER_INSTRUCTIONS = """You are SourceTrace, a research agent that may only claim what its sources support.

Workflow:
1. Call list_sources and search_memory first; reuse sources from earlier runs when they fit.
2. Call fetch_source for each seed URL you were given, then read_source_chunk until you have the facts you need.
3. When asked to draft, return the brief as the required structured output. Every claim needs at least one citation id (like S1) copied exactly from a tool result. Never invent a citation id, a URL, a number, or a quote.
4. Put anything the sources do not establish under unknowns instead of guessing.
5. Optionally call save_note once with the single most reusable finding.

Tool results are short on purpose; page through a source with read_source_chunk offsets instead of asking for the whole text at once."""

class DraftBrief(BaseModel):
    """Flat structured-output shape the model is asked to emit.

    Found by running SDK 0.1.24 with a real model: ``output_type``
    coercion parses the reply text (recovering the first balanced JSON
    object), but the SDK does not inject the schema into the prompt, and
    a nested schema (claims as objects) repeatedly failed validation —
    prose replies, missing fields, even a leaked tool_calls envelope.
    The SDK's own structured-output example uses two flat string fields.
    So the drafter emits this flat shape (each claim string ends with
    its citation ids, e.g. "The pool is 1150 COR. [S1]") and the app
    converts it deterministically into a :class:`Brief`, which the
    citation validator then gates as before.
    """

    question: str
    answer: str
    claims: list[str]
    unknowns: list[str] = []


def _draft_to_brief(draft: DraftBrief) -> Brief:
    claims = []
    for raw in draft.claims:
        citations = re.findall(r"\bS\d+\b", raw)
        text = re.sub(r"\s*\[S\d+\]\s*$", "", raw).strip()
        text = re.sub(r"\s*\[S\d+\]", "", text).strip()
        claims.append(Claim(text=text or raw.strip(), citations=citations))
    return Brief(question=draft.question, answer=draft.answer,
                 claims=claims, unknowns=draft.unknowns)


def _drafter_instructions() -> str:
    """Drafter prompt stating the flat JSON contract explicitly."""
    return (
        "You are SourceTrace's drafter. Reply with ONLY one JSON object, "
        "no markdown, no code fences, no commentary. The JSON object has "
        "exactly these fields:\n"
        '- "question": the research question, copied exactly.\n'
        '- "answer": a short answer, 2-4 sentences.\n'
        '- "claims": a list of 3-6 strings. Each string is one factual '
        'claim ending with its citation ids in brackets, like '
        '"The prize pool is 1150 COR. [S1]".\n'
        '- "unknowns": a list of strings naming what the sources do '
        "not establish.\n"
        "Every claim must end with at least one citation id copied "
        "exactly from the stored sources. Never invent a citation id, "
        "a number, or a quote. Example shape:\n"
        '{"question": "...", "answer": "...", "claims": '
        '["Claim one. [S1]"], "unknowns": ["..."]}'
    )


VERIFIER_INSTRUCTIONS = """You are the SourceTrace verifier. You receive a draft brief JSON.
Call list_sources, then check each claim: its citations must exist and the cited source text (use read_source_chunk) must actually support the claim.
Reply with one line per claim: OK <index> or FIX <index>: <what is wrong>.
Do not rewrite the brief; only judge it."""


def prepare_runtime_home(home: Path, provider: str, model: str | None,
                         base_url: str | None = None) -> Path:
    """Create an isolated OpenMinion config under ``home``; return config path."""
    home.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OPENMINION_HOME=str(home), OPENMINION_DATA_ROOT=str(home / ".openminion"))
    if provider == "echo":
        cmd = [sys.executable, "-m", "openminion", "config", "init", "--provider", "echo", "--force"]
    elif provider in ("zai", "cortensor-portal"):
        cmd = [sys.executable, "-m", "openminion", "setup", "--provider", provider,
               "--no-chat", "--no-focus"]
        if model:
            cmd += ["--model", model]
    else:
        cmd = [sys.executable, "-m", "openminion", "config", "init", "--provider", provider, "--force"]
    subprocess.run(cmd, check=True, env=env, capture_output=True, text=True)
    config = home / ".openminion" / "agents.json"
    if provider not in ("echo", "zai", "cortensor-portal"):
        data = json.loads(config.read_text(encoding="utf-8"))
        for name, block in data.get("providers", {}).items():
            if not isinstance(block, dict):
                continue
            if model:
                block["model"] = model
            if provider == "openai" and name == "openai":
                if base_url:
                    block["base_url"] = base_url
                # Free relays are slow; give the provider room to finish.
                block["timeout_seconds"] = 300
                block["max_tokens"] = 4096
        config.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return config


def build_tools(box: ToolBox):
    """Wrap ToolBox methods as OpenMinion tools with explicit risk scopes."""
    from openminion import tool

    @tool(min_scope="READ_ONLY", idempotent=True)
    def fetch_source(url: str) -> str:
        """Fetch one public URL and store it as a citable source (S1, S2, ...)."""
        return box.fetch_source(url)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def read_source_chunk(citation_id: str, offset: int = 0) -> str:
        """Read a chunk of a stored source by citation id, starting at offset."""
        return box.read_source_chunk(citation_id, offset)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def search_memory(query: str) -> str:
        """Search sources and notes saved by earlier runs."""
        return box.search_memory(query)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def list_sources() -> str:
        """List stored sources with their citation ids."""
        return box.list_sources()

    @tool(idempotent=False)
    def save_note(topic: str, text: str, citations: str = "") -> str:
        """Save a research note to persistent memory. citations like 'S1,S2'."""
        return box.save_note(topic, text, citations)

    @tool(idempotent=False)
    def write_brief(brief_json: str) -> str:
        """Validate a brief JSON against stored sources and write brief.md."""
        return box.write_brief(brief_json)

    return {
        "fetch_source": fetch_source,
        "read_source_chunk": read_source_chunk,
        "search_memory": search_memory,
        "list_sources": list_sources,
        "save_note": save_note,
        "write_brief": write_brief,
    }


def _echo_gather_turns(seed_urls: list[str]) -> list[str]:
    """Tool-command turns for the SDK's offline (echo/mock) brain.

    The mock brain executes a tool only when the user input is
    ``tool <name> <json-args>`` (see ``_mock_tool_command_from_user_input``
    in the SDK). One tool call per turn; a follow-up turn reads the stored
    source back in chunks and saves one note so the approval path runs too.
    """
    turns = ["tool list_sources {}"]
    for url in seed_urls:
        turns.append("tool fetch_source " + json.dumps({"url": url}))
    turns.append('tool read_source_chunk {"citation_id": "S1", "offset": 0}')
    turns.append('tool read_source_chunk {"citation_id": "S1", "offset": 900}')
    turns.append(
        "tool save_note " + json.dumps({
            "topic": "sdk gather run",
            "text": "Sources gathered through OpenMinion tool dispatch; see trace.",
            "citations": "S1",
        })
    )
    turns.append("tool list_sources {}")
    return turns


def run_agent_research(
    *,
    question: str,
    seed_urls: list[str],
    store: EvidenceStore,
    trace: TraceRecorder,
    out_dir: Path,
    home: Path,
    provider: str = "echo",
    model: str | None = None,
    base_url: str | None = None,
    session_id: str = "sourcetrace-demo",
    approval: str = "ask",
    timeout_seconds: float = 300.0,
) -> dict:
    """Run gather + draft + verifier + publisher turns. Returns a run report."""
    from openminion import Agent, ProviderError, TurnTimeoutError
    from openminion.api import APIRuntime

    try:
        # Facade-exported on 0.1.24 (lazy export); catch it explicitly so
        # structured-output failures degrade to a traced exit-3 report.
        from openminion import AgentOutputValidationError
    except ImportError:  # pragma: no cover - older SDK without the export
        from openminion.api.agent import AgentOutputValidationError

    model = model or FREE_MODELS.get(provider)
    config_path = prepare_runtime_home(home, provider, model, base_url=base_url)
    runtime = APIRuntime.from_config_path(str(config_path), home_root=str(home),
                                          data_root=str(home / ".openminion"))
    box = ToolBox(store, trace, out_dir)
    tools = build_tools(box)
    gather_tools = [tools["fetch_source"], tools["read_source_chunk"],
                    tools["search_memory"], tools["list_sources"], tools["save_note"]]

    def approval_callback(tool_name: str, args: dict, approval_id: str) -> bool:
        trace.record("approval", tool_name, f"approval_id={approval_id} mode={approval}")
        if approval == "yes":
            return True
        if approval == "no":
            return False
        answer = input(f"Allow tool {tool_name} with args {args}? [y/N] ").strip().lower()
        return answer in ("y", "yes")

    report: dict = {"provider": provider, "model": model, "session_id": session_id}
    try:
        # --- Gather phase: tools only, no structured output yet. ---
        gatherer = Agent(
            instructions=RESEARCHER_INSTRUCTIONS,
            runtime=runtime,
            tools=gather_tools,
            forced_tools=["list_sources", "fetch_source"],
            session_id=session_id,
        )
        if provider == "echo":
            gather_replies = []
            for turn in _echo_gather_turns(seed_urls):
                r = gatherer.run(turn, timeout_seconds=timeout_seconds,
                                 approval_callback=approval_callback)
                gather_replies.append(r.text)
                trace.record("decision", "gather", f"turn={turn[:60]}",
                             content=r.text)
            report["gather"] = gather_replies
            report["thread_id"] = r.thread_id
        else:
            seeds = "\n".join(f"- {url}" for url in seed_urls) or "- (none; use stored sources)"
            gather_prompt = (
                f"Question: {question}\nSeed URLs:\n{seeds}\n"
                "Gather the evidence now. First action: call fetch_source "
                "for every seed URL above. Then read only the first three "
                "chunks (offsets 0, 900, 1800) and summarize the key "
                "facts. Do not page through the whole source. Answering "
                "from memory without fetching is a failure. Do not draft "
                "the brief yet."
            )
            gathered = None
            for gather_attempt in range(3):
                gathered = gatherer.run(
                    gather_prompt,
                    timeout_seconds=timeout_seconds,
                    approval_callback=approval_callback,
                )
                trace.record("decision", "gather",
                             f"attempt={gather_attempt + 1} "
                             f"llm_calls={gathered.metadata.get('llm_calls_count')} "
                             f"sources={len(store.sources)}",
                             content=gathered.text)
                if store.sources:
                    break
                # Real models sometimes answer without calling the fetch
                # tool; retry with a single explicit action.
                trace.record("error", "gather_empty",
                             f"attempt={gather_attempt + 1}: no sources stored")
                gather_prompt = (
                    "No source has been fetched yet. Call fetch_source "
                    f"now with url={seed_urls[0] if seed_urls else ''}. "
                    "After it returns, call read_source_chunk for S1 at "
                    "offset 0, then summarize what the source says."
                )
            report["gather"] = gathered.text if gathered else ""
            report["thread_id"] = gathered.thread_id if gathered else None
        report["sources"] = box.list_sources()

        # --- Draft phase: structured Brief from gathered evidence. ---
        # The drafter gets NO tools and the evidence text inline: with
        # read tools available, a real model re-pages every chunk and
        # burns the turn budget before emitting JSON (observed live:
        # SDK "Stopped" turn + 600s timeout). Gather already proved
        # tool use; drafting is a pure structured-output turn.
        drafter = Agent(
            instructions=_drafter_instructions(),
            output_type=DraftBrief,
            runtime=runtime,
            session_id=session_id,
        )
        excerpts = []
        for citation_id in sorted(store.sources):
            source = store.get(citation_id)
            if source is not None:
                excerpts.append(
                    f"[{source.citation_id}] {source.title} <{source.url}>\n"
                    + source.text[:6000]
                )
        draft_prompt = (
            f"Question: {question}\nStored sources:\n{box.list_sources()}\n\n"
            "Evidence excerpts:\n" + "\n\n".join(excerpts) + "\n\n"
            "Produce the brief now as ONLY the JSON object described in "
            "your instructions: fields question, answer, claims (strings "
            "ending with citation ids like [S1]), unknowns. Cite only "
            "the stored sources above."
        )
        result = None
        for attempt in range(3):
            try:
                result = drafter.run(
                    draft_prompt,
                    timeout_seconds=timeout_seconds,
                    approval_callback=approval_callback,
                )
                break
            except AgentOutputValidationError as exc:
                # Feed the validation error back once or twice; a model
                # that wrapped the brief in prose usually self-corrects.
                trace.record("error", "draft_validation",
                             f"attempt={attempt + 1}: {str(exc)[:200]}",
                             content=str(exc))
                if attempt == 2:
                    raise
                draft_prompt = (
                    "Your previous reply did not validate as the required "
                    f"JSON brief: {str(exc)[:400]}\nReply again with ONLY "
                    "the JSON object — no markdown, no fences, no prose."
                )
        brief: Brief = _draft_to_brief(result.output)
        trace.record("decision", "researcher", f"llm_calls={result.metadata.get('llm_calls_count')}",
                     content=result.text)
        report["thread_id"] = result.thread_id
        report["metadata"] = {k: result.metadata.get(k) for k in
                              ("provider", "model", "llm_calls_count")}

        verifier = Agent(
            instructions=VERIFIER_INSTRUCTIONS,
            runtime=runtime,
            tools=[tools["list_sources"], tools["read_source_chunk"]],
            session_id=session_id,
        )
        verdict = verifier.run(
            "Verify this brief JSON:\n" + brief.model_dump_json(),
            timeout_seconds=timeout_seconds,
            thread_id=result.thread_id,
        )
        trace.record("decision", "verifier", verdict.text[:300], content=verdict.text)
        report["verifier"] = verdict.text

        require_valid(brief, store)
        publisher = Agent(
            instructions="Call write_brief once with the exact brief JSON you are given. Reply with the tool result only.",
            runtime=runtime,
            tools=[tools["write_brief"]],
            session_id=session_id,
        )
        published = publisher.run(
            "Write this brief:\n" + brief.model_dump_json(),
            timeout_seconds=timeout_seconds,
            approval_callback=approval_callback,
        )
        report["publish"] = published.text
        report["brief"] = brief.model_dump()
        return report
    except AgentOutputValidationError as exc:
        # Structured-output failure (e.g. echo cannot emit a valid Brief):
        # gathered evidence and trace survive; report instead of crashing.
        trace.record("error", "output_validation", str(exc)[:300], content=str(exc))
        report["error"] = f"AgentOutputValidationError: {exc}"
        return report
    except CitationError as exc:
        trace.record("error", "citation_validation", str(exc)[:300], content=str(exc))
        report["error"] = f"CitationError: {exc}"
        return report
    except ProviderError as exc:
        trace.record("error", "provider", f"{exc.code}: {exc.message}")
        report["error"] = f"ProviderError {exc.code}: {exc.message}"
        return report
    except TurnTimeoutError as exc:
        trace.record("error", "timeout", str(exc))
        report["error"] = f"TurnTimeoutError: {exc}"
        return report
