"""HTML report acceptance tests using normalized synthetic data."""
import csv
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from plateaudit.audit import audit, audit_with_rows
from plateaudit.html_report import render_html


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.links = []
        self.cells = []
        self.tags = []
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.tags.append(tag)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs["href"])
        if "class" in attrs and "well" in attrs["class"].split():
            self.cells.append((tag, attrs))


class HtmlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def files(self, plans, receipts, observations):
        fields = [
            ("run_id", "plate_id", "well", "sample_id", "channel", "read_index"),
            ("run_id", "plate_id", "well", "sample_id", "status"),
            ("run_id", "plate_id", "well", "channel", "read_index", "value", "sample_id"),
        ]
        paths = []
        for role, header, rows in zip(("plan", "execution", "observed"), fields, (plans, receipts, observations)):
            path = self.directory / f"{role}.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerows(rows)
            paths.append(path)
        return paths

    def render(self, paths, size=96):
        report, tables = audit_with_rows(*paths, size)
        return report, render_html(report, tables)

    def test_multiplate_and_distinct_state(self):
        paths = self.files([("R", "P1", "A1", "S1", "x", "1"),
                            ("R", "P1", "B2", "S1", "x", "1"),
                            ("R", "P2", "A01", "S2", "y", "1")],
                           [("R", "P1", "A01", "S1", "success"),
                            ("R", "P1", "B2", "S1", "success"),
                            ("R", "P2", "A01", "S2", "skipped")],
                           [("R", "P1", "b2", "x", "1", "0", "S1"),
                            ("R", "P2", "a1", "x", "1", "7", "S1")])
        report, html = self.render(paths)
        doc = Document(html)
        self.assertEqual(len(doc.cells), 192)
        self.assertEqual(html.count("<h2>R / P1</h2>"), 1)
        self.assertEqual(html.count("<h2>R / P2</h2>"), 1)
        self.assertIn("missing_read", html)
        self.assertIn("unplanned_read", html)
        self.assertIn("observed_execution_mismatch", html)
        self.assertIn("read_after_skipped", html)
        states = {a["href"]: a["class"] for _, a in doc.cells if "href" in a}
        self.assertEqual(states["#well-1-A01"], "well finding")
        self.assertEqual(states["#well-1-B02"], "well clear")
        self.assertEqual(states["#well-2-A01"], "well finding")
        self.assertEqual(len(doc.ids), len(set(doc.ids)))
        self.assertTrue(all(link.startswith("#") and link[1:] in doc.ids for link in doc.links))
        self.assertEqual(report, audit(*paths))
        for source in report["inputs"].values():
            self.assertIn(source["sha256"], html)

    def test_skipped_and_unused(self):
        paths = self.files([("R", "P", "A1", "S", "x", "1")],
                           [("R", "P", "a01", "S", "skipped")], [])
        r, html = self.render(paths)
        doc = Document(html)
        self.assertEqual(r["issue_count"], 0)
        self.assertEqual(sum(a["class"] == "well skipped" for _, a in doc.cells), 1)
        self.assertEqual(sum(a["class"] == "well unused" for _, a in doc.cells), 95)
        self.assertIn("Skipped without findings", html)

    def test_384_geometry_and_run_isolation(self):
        paths = self.files([("R", "P", "P24", "S", "x", "1"),
                            ("R2", "P", "P24", "S", "x", "1")],
                           [("R", "P", "P24", "S", "success"),
                            ("R2", "P", "p24", "S", "success")],
                           [("R", "P", "P24", "x", "1", "0", "S")])
        _, html = self.render(paths, 384)
        doc = Document(html)
        self.assertEqual(len(doc.cells), 768)
        states = {a["href"]: a["class"] for _, a in doc.cells if "href" in a}
        self.assertEqual(states["#well-1-P24"], "well clear")
        self.assertEqual(states["#well-2-P24"], "well finding")

    def test_unexpected_plate_without_plan(self):
        paths = self.files([("R", "P", "A1", "S", "x", "1")],
                           [("R", "P", "A1", "S", "success")],
                           [("R", "Other", "A1", "x", "1", "9", "S")])
        _, html = self.render(paths)
        self.assertIn("<h2>R / Other</h2>", html)
        self.assertIn("read_without_receipt", html)
        self.assertIn("unplanned_read", html)

    def test_escaped_identifiers_and_no_external_dependencies(self):
        run = "<script>alert(1)</script>"
        plate = '" onmouseover="bad'
        sample = "<img src=x onerror=bad>"
        channel = "<b>text</b>"
        paths = self.files([(run, plate, "A1", sample, channel, "1")],
                           [(run, plate, "A1", sample, "success")],
                           [(run, plate, "A1", channel, "1", "", sample)])
        _, html = self.render(paths)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;img", html)
        self.assertIn("&quot; onmouseover=&quot;bad", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("<img", html)
        doc = Document(html)
        self.assertFalse(set(doc.tags) & {"script", "iframe", "img", "link"})
        self.assertTrue(all(href.startswith("#") for href in doc.links))
        self.assertIn("default-src 'none'", html)
        self.assertIn("blank_read", html)

    def test_clean_and_findings_exit_behavior(self):
        def call(paths):
            args = [sys.executable, "-m", "plateaudit", "--format", "html", "--plan", str(paths[0]),
                    "--execution", str(paths[1]), "--observed", str(paths[2])]
            content = [p.read_bytes() for p in paths]
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(content, [p.read_bytes() for p in paths])
            return result
        plans = [("R", "P", "A1", "S", "x", "1")]
        receipt = [("R", "P", "A1", "S", "success")]
        r = call(self.files(plans, receipt, [("R", "P", "A1", "x", "1", "0", "S")]))
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("<!doctype html>"))
        r = call(self.files(plans, receipt, []))
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing_read", r.stdout)
        r = call(self.files(plans, receipt, [("R", "P", "A1", "x", "1", "NaN", "S")]))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")

    def test_deterministic_output(self):
        paths = self.files([("R", "P", "A1", "S", "x", "1")],
                           [("R", "P", "A1", "S", "success")], [])
        report, html = self.render(paths)
        self.assertEqual((report, html), self.render(paths))


if __name__ == "__main__":
    unittest.main()
