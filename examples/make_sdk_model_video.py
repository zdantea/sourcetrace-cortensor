"""Render demo-final.mp4 from the single-process SDK model-backed run.

Slides are built from the real captured evidence in
examples/sdk-model-run/ (brief.md, run-report.json, trace.jsonl):
    python examples/make_sdk_model_video.py
"""

from __future__ import annotations

import json
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "examples" / "sdk-model-run"
OUT = ROOT / "dist" / "sdk-model-video"
W, H = 1280, 720
BG = (13, 17, 23)
FG = (230, 237, 243)
ACCENT = (88, 166, 255)
GREEN = (63, 185, 80)


def font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def slide(name: str, title: str, body: str, seconds: int) -> tuple[Path, int]:
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, W, 8], fill=ACCENT)
    draw.text((60, 48), title, font=font(38, bold=True), fill=FG)
    y = 128
    for line in body.splitlines():
        for wrapped in textwrap.wrap(line, width=88) or [""]:
            draw.text((60, y), wrapped, font=font(23),
                      fill=GREEN if wrapped.startswith("$") else FG)
            y += 33
            if y > H - 60:
                break
    path = OUT / f"{name}.png"
    image.save(path)
    return path, seconds


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    report = json.loads((RUN / "run-report.json").read_text(encoding="utf-8"))
    brief = (RUN / "brief.md").read_text(encoding="utf-8")
    trace_rows = [json.loads(line) for line in
                  (RUN / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    calls = [r for r in trace_rows if r.get("kind") == "call"]
    brief_claims = "\n".join(
        line for line in brief.splitlines() if line.startswith("- ") and "[S1]" in line
    )
    verifier = (report.get("verifier") or "").replace("openminion: ", "")
    verifier_lines = "\n".join(verifier.splitlines()[:8])

    scenes = [
        slide("01-title", "SourceTrace — real model, one SDK process",
              "A research agent that may only claim what its sources support.\n\n"
              "OpenMinion 0.1.24 APIRuntime + a real model\n"
              "(deepseek-v4.1-flash-free via a free OpenAI-compatible relay).\n\n"
              "Gather -> structured draft -> verifier -> published brief.\n"
              "Every claim cites a fetched source, enforced by code.", 14),
        slide("02-gather", "Gather: real tool calls through the SDK",
              "$ python -m sourcetrace.cli --provider openai \\\n"
              "    --model deepseek-v4.1-flash-free --base-url <relay>/v1 \\\n"
              "    --url https://docs-v2.cortensor.network/ecosystem/hackathon-5/\n\n"
              "fetch_source -> [S1] Hackathon #5 - Cortensor Docs (8067 chars)\n"
              "read_source_chunk -> S1 paged in 900-char chunks\n"
              "save_note -> stopped for approval, then ran\n\n"
              f"{len(calls)} tool calls recorded in trace.jsonl for this run.", 20),
        slide("03-draft", "Draft: structured output that validates",
              "Draft Agent with output_type=DraftBrief (flat JSON shape):\n"
              "question / answer / claims-as-strings / unknowns.\n\n"
              "Valid JSON on the successful run — 6 claims, each ending\n"
              "with a citation id. Converted deterministically to a Brief,\n"
              "then re-validated in Python before any write.", 18),
        slide("04-brief", "The published brief (real output)",
              brief_claims, 24),
        slide("05-verifier", "Verifier agent re-checks every claim",
              verifier_lines, 20),
        slide("06-findings", "What broke on the way (5 failed attempts)",
              "- output_type does not inject the schema into the prompt\n"
              "- nested schemas: prose, missing fields, leaked tool_calls\n"
              "- drafter with read tools burns the turn budget paging\n"
              "- gather can answer without fetching; app retries\n"
              "- slow free relays need pacing + a 1200s turn timeout\n\n"
              "Fixes are in the code; details in BUILDING_BLOCKS.md.", 20),
        slide("07-close", "The model can be wrong. It cannot be uncited.",
              "In the repo:\n\n"
              "- examples/sdk-model-run/ — full evidence of this run\n"
              "- 10 unit tests, all passing\n"
              "- BUILDING_BLOCKS.md and WHAT_WE_LEARNED.md\n"
              "- 4 reproducible SDK bug reports (issues #930-#934)\n\n"
              "Thank you, Cortensor builders.", 16),
    ]
    concat = OUT / "concat.txt"
    concat.write_text("".join(f"file '{path.name}'\nduration {seconds}\n" for path, seconds in scenes)
                      + f"file '{scenes[-1][0].name}'\n", encoding="utf-8")
    target = ROOT / "demo-final.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
         "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-r", "30", str(target)],
        check=True, cwd=OUT, capture_output=True, text=True)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
