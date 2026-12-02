"""SourceTrace command line.

Two modes:
- ``--self-test``: no model, no SDK import. Exercises the exact tool
  implementations, citation validation, persistent memory, and trace
  rendering against local fixture pages. This proves the workflow logic;
  it does not prove model-selected tool use.
- agent mode (default): runs the OpenMinion researcher + verifier agents.
  With ``--provider echo`` this exercises SDK plumbing only; use a real
  provider (openrouter free, zai glm-4.7-flash, ollama, cortensor-portal)
  for a model-backed run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .citations import Brief, Claim, render_markdown, validate_brief
from .evidence import EvidenceStore
from .tools_impl import ToolBox
from .trace import TraceRecorder

FIXTURE_PAGES = {
    "fixture://cortensor": (
        "Cortensor overview",
        "Cortensor is a decentralized inference network. Its hackathon number five "
        "asks builders to build a small working agent with the OpenMinion 0.1 Python SDK "
        "and report what worked and what broke. The prize pool is 1150 dollars paid in COR, "
        "split 500, 300, 200, 100, and 50 across five places, half liquid and half in a "
        "one month staking lock.",
    ),
    "fixture://openminion": (
        "OpenMinion SDK",
        "OpenMinion is a local first Python runtime for tool using AI agents. The public "
        "facade exports Agent, tool, ProviderError, and TurnTimeoutError. Read only tools "
        "declared with min scope READ_ONLY run without confirmation, while write tools go "
        "through an approval callback. Sessions persist under a session id so a later run "
        "can resume the same thread.",
    ),
}


def run_self_test(out_dir: Path, data_dir: Path) -> int:
    store = EvidenceStore(data_dir / "evidence.json")
    trace = TraceRecorder(out_dir / "trace.jsonl")
    box = ToolBox(store, trace, out_dir)
    print("[self-test] fetch fixture sources through the real tool implementations")
    for url, (title, text) in FIXTURE_PAGES.items():
        source = store.add_source(url, title, text)
        trace.record("result", "fetch_source", f"[{source.citation_id}] {title} (fixture)", content=text)
        print(" ", source.summary().splitlines()[0])
    print("[self-test] chunk paging + memory search")
    print(" ", box.read_source_chunk("S1", 0).splitlines()[0])
    print(" ", box.search_memory("staking lock").splitlines()[0])
    print("[self-test] save a note (write tool path, approval handled by SDK in agent mode)")
    print(" ", box.save_note("prize split", "Pool 1150 COR split 500/300/200/100/50.", "S1"))
    brief = Brief(
        question="What does Cortensor Hackathon #5 ask builders to do, and how is the prize split?",
        answer="Build a small working OpenMinion agent and report findings; the 1150 COR pool "
               "is split 500/300/200/100/50 with half in a one-month staking lock.",
        claims=[
            Claim(text="Hackathon #5 asks for a small working agent built with the OpenMinion 0.1 Python SDK.",
                  citations=["S1"]),
            Claim(text="The prize pool is 1150 dollars in COR, split 500, 300, 200, 100, 50.",
                  citations=["S1"]),
            Claim(text="Half of each prize is liquid and half sits in a one-month staking lock.",
                  citations=["S1"]),
            Claim(text="OpenMinion read-only tools run without confirmation; write tools use an approval callback.",
                  citations=["S2"]),
        ],
        unknowns=["The fixture pages do not state the exact submission repository URL."],
    )
    problems = validate_brief(brief, store)
    print(f"[self-test] citation validation problems: {problems}")
    bad = Brief(question="x", answer="y", claims=[Claim(text="Invented claim.", citations=["S99"])])
    print(f"[self-test] invented citation correctly rejected: {bool(validate_brief(bad, store))}")
    print("[self-test] write brief through the write tool")
    print(" ", box.write_brief(brief.model_dump_json()))
    trace.render_html(out_dir / "trace.html")
    print(f"[self-test] trace written: {out_dir / 'trace.jsonl'} and trace.html")
    print("[self-test] brief preview:")
    print(render_markdown(brief, store))
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sourcetrace")
    parser.add_argument("--question", default="What does Cortensor Hackathon #5 ask builders to do, and how is the prize split?")
    parser.add_argument("--url", action="append", default=[], help="seed URL (repeatable)")
    parser.add_argument("--out", default="dist/demo")
    parser.add_argument("--data", default=".sourcetrace-data")
    parser.add_argument("--home", default=".openminion-home")
    parser.add_argument("--provider", default="echo",
                        choices=["echo", "openrouter", "zai", "ollama", "cortensor-portal", "openai"])
    parser.add_argument("--model", default=None)
    parser.add_argument("--base-url", default=None,
                        help="OpenAI-compatible base URL for --provider openai (e.g. a free relay)")
    parser.add_argument("--session-id", default="sourcetrace-demo")
    parser.add_argument("--approval", default="ask", choices=["ask", "yes", "no"])
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    out_dir, data_dir = Path(args.out), Path(args.data)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.self_test:
        return run_self_test(out_dir, data_dir)

    from .agent_app import run_agent_research

    store = EvidenceStore(data_dir / "evidence.json")
    trace = TraceRecorder(out_dir / "trace.jsonl")
    report = run_agent_research(
        question=args.question, seed_urls=args.url, store=store, trace=trace,
        out_dir=out_dir, home=Path(args.home), provider=args.provider,
        model=args.model, base_url=args.base_url, session_id=args.session_id, approval=args.approval,
        timeout_seconds=args.timeout,
    )
    trace.render_html(out_dir / "trace.html")
    (out_dir / "run-report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: report.get(k) for k in ("provider", "model", "thread_id", "publish", "error")}, indent=2))
    return 0 if "error" not in report else 3


if __name__ == "__main__":
    raise SystemExit(main())
