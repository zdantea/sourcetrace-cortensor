"""Render demo.mp4 from real captured output using Pillow + ffmpeg.

Run after the self-test so dist/demo/brief.md and trace.html exist:
    python -m sourcetrace.cli --self-test --out dist/demo
    python examples/make_demo_video.py
"""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist" / "demo-video"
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
    draw.text((60, 48), title, font=font(40, bold=True), fill=FG)
    y = 130
    for line in body.splitlines():
        for wrapped in textwrap.wrap(line, width=86) or [""]:
            draw.text((60, y), wrapped, font=font(24), fill=GREEN if wrapped.startswith("$") else FG)
            y += 34
    path = OUT / f"{name}.png"
    image.save(path)
    return path, seconds


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    brief = (ROOT / "dist/demo/brief.md").read_text(encoding="utf-8")
    brief_lines = "\n".join(brief.splitlines()[5:13])
    scenes = [
        slide("01-title", "SourceTrace",
              "A research agent that may only claim what its sources support.\n\n"
              "Built on the OpenMinion 0.1 Python SDK for Cortensor Hackathon #5.\n\n"
              "Every claim must cite a fetched source — enforced by code, not by prompt.", 9),
        slide("02-selftest", "Offline self-test (real tool code)",
              "$ python -m sourcetrace.cli --self-test\n\n"
              "[S1] Cortensor overview  sha256=afbb9fcc3aee  chars=339\n"
              "[S2] OpenMinion SDK  sha256=28f5b9d6d11a  chars=350\n\n"
              "Chunk paging, memory search, and a saved note —\n"
              "the exact tool implementations the agent calls.", 16),
        slide("03-citations", "The citation gate",
              "Invented citation [S99] correctly rejected: True\n\n"
              + brief_lines, 18),
        slide("04-livefetch", "Live fetch through fetch_source",
              "$ fetch_source('https://docs-v2.cortensor.network/ecosystem/hackathon-5/')\n\n"
              "[S1] Hackathon #5 - Cortensor Docs  chars=8067\n"
              "search_memory('prize pool staking') -> [S1] score=19\n"
              "read_source_chunk('S1', 0) -> chars 0-900/8067 next_offset=900\n\n"
              "Full text stored locally; 900-char chunks stay under\n"
              "OpenMinion's 1200-char tool-message clip.", 18),
        slide("05-trace", "Diagnostic trace",
              "trace.jsonl + trace.html record every event:\n\n"
              "- call: fetch_source / search_memory / write_brief\n"
              "- result: citation id, title, HTTP status\n"
              "- decision: validated claims, verifier verdict\n"
              "- approval: tool name + approval id\n"
              "- error: provider and timeout failures\n\n"
              "Each row carries timing and a SHA-256 of the content seen.", 16),
        slide("06-modelrun", "Real model run",
              "$ python -m sourcetrace.cli --provider zai --approval ask\n\n"
              "Researcher agent -> structured Brief (output_type)\n"
              "Verifier agent -> re-checks claims on the same thread\n"
              "Human approval -> write_brief writes brief.md\n\n"
              "Free-first providers: zai glm-4.7-flash, OpenRouter free,\n"
              "Ollama local, Cortensor Portal.", 16),
        slide("07-close", "The model can be wrong. It cannot be uncited.",
              "In the repo:\n\n"
              "- 10 unit tests, all passing\n"
              "- BUILDING_BLOCKS.md and WHAT_WE_LEARNED.md\n"
              "- Two reproducible SDK bug reports with proposed fixes:\n"
              "  @tool silently drops *args/**kwargs;\n"
              "  blank session_id silently becomes a random session\n\n"
              "Thank you, Cortensor builders.", 14),
    ]
    concat = OUT / "concat.txt"
    concat.write_text("".join(f"file '{path.name}'\nduration {seconds}\n" for path, seconds in scenes)
                      + f"file '{scenes[-1][0].name}'\n", encoding="utf-8")
    target = ROOT / "demo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
         "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-r", "30", str(target)],
        check=True, cwd=OUT, capture_output=True, text=True)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
