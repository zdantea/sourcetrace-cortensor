"""Unit tests for SourceTrace logic. These never import openminion."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sourcetrace.citations import Brief, Claim, CitationError, render_markdown, require_valid, validate_brief
from sourcetrace.evidence import TOOL_RESULT_BUDGET, EvidenceStore, extract_text
from sourcetrace.tools_impl import ToolBox
from sourcetrace.trace import TraceRecorder


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "evidence.json"
        self.store = EvidenceStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_dedupe(self):
        a = self.store.add_source("https://example.test/a", "A", "alpha beta gamma " * 10)
        b = self.store.add_source("https://example.test/a", "A", "alpha beta gamma " * 10)
        self.assertEqual(a.citation_id, b.citation_id)
        self.assertEqual(len(self.store.sources), 1)

    def test_persistence_across_instances(self):
        self.store.add_source("https://example.test/a", "A", "persistent memory works " * 5)
        reopened = EvidenceStore(self.path)
        self.assertIn("S1", reopened.sources)
        self.assertIn("[S1]", reopened.search("persistent"))

    def test_chunk_paging(self):
        self.store.add_source("https://example.test/long", "Long", "x" * 2500)
        first = self.store.chunk("S1", 0)
        self.assertIn("next_offset=900", first)
        self.assertIn("unknown citation", self.store.chunk("S9"))

    def test_summary_fits_tool_budget(self):
        source = self.store.add_source("https://example.test/big", "Big", "word " * 2000)
        self.assertLessEqual(len(source.summary()), TOOL_RESULT_BUDGET)
        self.assertLessEqual(len(self.store.chunk("S1", 0)), TOOL_RESULT_BUDGET + 120)

    def test_extract_html(self):
        title, text = extract_text(
            b"<html><head><title>Hi</title><script>evil()</script></head>"
            b"<body><p>Hello <b>world</b></p></body></html>", "text/html")
        self.assertEqual(title, "Hi")
        self.assertIn("Hello world", text)
        self.assertNotIn("evil", text)


class CitationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = EvidenceStore(Path(self.tmp.name) / "evidence.json")
        self.store.add_source("https://example.test/a", "A", "the pool is 1150 COR " * 4)

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_brief(self):
        brief = Brief(question="q", answer="a",
                      claims=[Claim(text="Pool is 1150.", citations=["S1"])])
        self.assertEqual(validate_brief(brief, self.store), [])
        require_valid(brief, self.store)
        self.assertIn("[S1]", render_markdown(brief, self.store))

    def test_missing_and_unknown_citations_rejected(self):
        brief = Brief(question="q", answer="a", claims=[
            Claim(text="No citation.", citations=[]),
            Claim(text="Invented.", citations=["S99"]),
        ])
        problems = validate_brief(brief, self.store)
        self.assertEqual(len(problems), 2)
        with self.assertRaises(CitationError):
            require_valid(brief, self.store)


class ToolBoxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = EvidenceStore(root / "evidence.json")
        self.trace = TraceRecorder(root / "trace.jsonl")
        self.box = ToolBox(self.store, self.trace, root / "out")
        self.store.add_source("https://example.test/a", "A", "agents need citations " * 6)

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_note_rejects_unknown_citation(self):
        self.assertIn("ERROR", self.box.save_note("t", "x", "S7"))
        self.assertIn("Saved", self.box.save_note("t", "x", "S1"))

    def test_write_brief_validates_then_writes(self):
        bad = Brief(question="q", answer="a", claims=[Claim(text="fake", citations=["S3"])])
        self.assertIn("ERROR", self.box.write_brief(bad.model_dump_json()))
        good = Brief(question="q", answer="a", claims=[Claim(text="real", citations=["S1"])])
        self.assertIn("Wrote", self.box.write_brief(good.model_dump_json()))
        self.assertTrue((Path(self.tmp.name) / "out" / "brief.md").exists())

    def test_trace_records_calls_and_renders(self):
        self.box.search_memory("citations")
        html_path = self.trace.render_html(Path(self.tmp.name) / "trace.html")
        self.assertIn("search_memory", html_path.read_text(encoding="utf-8"))
        self.assertTrue(any(e.kind == "call" for e in self.trace.events))


if __name__ == "__main__":
    unittest.main()
