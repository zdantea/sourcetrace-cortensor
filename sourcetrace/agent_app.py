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
import subprocess
import sys
from pathlib import Path

from .citations import Brief, require_valid
from .evidence import EvidenceStore
from .tools_impl import ToolBox
from .trace import TraceRecorder

FREE_MODELS = {
    "openrouter": "nvidia/nemotron-3-ultra-550b-a55b:free",
    "zai": "glm-4.7-flash",
    "ollama": "llama3.1",
    "cortensor-portal": None,  # Portal chooses the hosted model.
}

RESEARCHER_INSTRUCTIONS = """You are SourceTrace, a research agent that may only claim what its sources support.

Workflow:
1. Call list_sources and search_memory first; reuse sources from earlier runs when they fit.
2. Call fetch_source for each seed URL you were given, then read_source_chunk until you have the facts you need.
3. When asked to draft, return the brief as the required structured output. Every claim needs at least one citation id (like S1) copied exactly from a tool result. Never invent a citation id, a URL, a number, or a quote.
4. Put anything the sources do not establish under unknowns instead of guessing.
5. Optionally call save_note once with the single most reusable finding.

Tool results are short on purpose; page through a source with read_source_chunk offsets instead of asking for the whole text at once."""

VERIFIER_INSTRUCTIONS = """You are the SourceTrace verifier. You receive a draft brief JSON.
Call list_sources, then check each claim: its citations must exist and the cited source text (use read_source_chunk) must actually support the claim.
Reply with one line per claim: OK <index> or FIX <index>: <what is wrong>.
Do not rewrite the brief; only judge it."""


def prepare_runtime_home(home: Path, provider: str, model: str | None) -> Path:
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
    if model and provider not in ("echo", "zai", "cortensor-portal"):
        data = json.loads(config.read_text(encoding="utf-8"))
        for block in data.get("providers", {}).values():
            if isinstance(block, dict):
                block["model"] = model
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
    session_id: str = "sourcetrace-demo",
    approval: str = "ask",
    timeout_seconds: float = 300.0,
) -> dict:
    """Run gather + draft + verifier + publisher turns. Returns a run report."""
    from openminion import Agent, ProviderError, TurnTimeoutError
    from openminion.api import APIRuntime

    try:
        # Not exported by the public facade in 0.1.24; import defensively.
        from openminion.api.agent import AgentOutputValidationError
    except ImportError:  # pragma: no cover - future SDK may export it
        AgentOutputValidationError = ()  # type: ignore[assignment]

    model = model or FREE_MODELS.get(provider)
    config_path = prepare_runtime_home(home, provider, model)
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
            gathered = gatherer.run(
                f"Question: {question}\nSeed URLs:\n{seeds}\n"
                "Gather the evidence now: fetch the seed URLs and read the "
                "chunks you need. Do not draft the brief yet.",
                timeout_seconds=timeout_seconds,
                approval_callback=approval_callback,
            )
            trace.record("decision", "gather",
                         f"llm_calls={gathered.metadata.get('llm_calls_count')}",
                         content=gathered.text)
            report["gather"] = gathered.text
            report["thread_id"] = gathered.thread_id
        report["sources"] = box.list_sources()

        # --- Draft phase: structured Brief from gathered evidence. ---
        drafter = Agent(
            instructions=RESEARCHER_INSTRUCTIONS,
            output_type=Brief,
            runtime=runtime,
            tools=[tools["list_sources"], tools["read_source_chunk"],
                   tools["search_memory"]],
            session_id=session_id,
        )
        result = drafter.run(
            f"Question: {question}\nThe evidence is gathered and stored. "
            "Produce the structured brief now, citing only stored sources.",
            timeout_seconds=timeout_seconds,
            approval_callback=approval_callback,
        )
        brief: Brief = result.output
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
    except ProviderError as exc:
        trace.record("error", "provider", f"{exc.code}: {exc.message}")
        report["error"] = f"ProviderError {exc.code}: {exc.message}"
        return report
    except TurnTimeoutError as exc:
        trace.record("error", "timeout", str(exc))
        report["error"] = f"TurnTimeoutError: {exc}"
        return report
