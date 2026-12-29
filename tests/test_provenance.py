"""Regression tests for source-to-finding evidence and strict provenance replay."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from plateaudit.audit import InputError, audit_with_rows
from plateaudit.html_report import render_html
from plateaudit.normalize import normalize_wide
from plateaudit.provenance import attach_verified_provenance
from test_normalize import CONFIG, dump


class VerifiedProvenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root / "wide.csv"
        self.manifest = self.root / "manifest.json"
        self.sidecar = self.root / "provenance.json"
        self.observed = self.root / "observed.csv"
        self.plan = self.root / "plan.csv"
        self.execution = self.root / "execution.csv"
        cfg = copy.deepcopy(CONFIG)
        cfg["ignore_columns"] = ["note"]
        self.raw.write_bytes(b'well,note,x,y\nA1,"two\nlines",0,\n\nA01,other,7,9\n')
        self.manifest.write_bytes(dump(cfg))
        data, self.prov = normalize_wide(self.raw.read_bytes(), self.manifest.read_bytes(),
                                         source_name=self.raw.name, manifest_name=self.manifest.name)
        self.observed.write_bytes(data)
        self.write_sidecar(self.prov)
        self.plan.write_text("run_id,plate_id,well,sample_id,channel,read_index\nR,P1,A01,S,x,1\n")
        self.execution.write_text("run_id,plate_id,well,sample_id,status\nR,P1,A01,S,success\n")

    def write_sidecar(self, obj):
        self.sidecar.write_text(json.dumps(obj))

    def verified(self, size=96):
        report, tables = audit_with_rows(self.plan, self.execution, self.observed, size)
        return attach_verified_provenance(report, tables, self.sidecar, self.raw,
                                          self.manifest), report, tables

    def command(self, fmt="json"):
        return [sys.executable, "-m", "plateaudit", "--plan", str(self.plan),
                "--execution", str(self.execution), "--observed", str(self.observed),
                "--format", fmt, "--provenance", str(self.sidecar), "--raw-source",
                str(self.raw), "--import-manifest", str(self.manifest)]

    def test_each_duplicate_and_blank_has_exact_raw_cell(self):
        extended, old, tables = self.verified()
        self.assertEqual(old["schema"], "plateaudit.report.v1")
        self.assertEqual(extended["schema"], "plateaudit.report.v2")
        self.assertEqual(old["issue_count"], extended["issue_count"])
        self.assertEqual(extended["import_provenance"]["verification"], "reproduced")
        for finding in extended["issues"]:
            for evidence in finding["evidence"]:
                if evidence["source"] == "observed":
                    expected = self.prov["links"][evidence["line"] - 2]
                    self.assertEqual(evidence["raw_cell"], expected)
                else:
                    self.assertNotIn("raw_cell", evidence)
        blank = next(f for f in extended["issues"] if f["code"] == "blank_read")
        self.assertEqual(blank["evidence"][0]["raw_cell"]["raw_record_end_line"], 3)
        self.assertEqual(blank["evidence"][0]["raw_cell"]["raw_column_index"], 4)
        duplicate = next(f for f in extended["issues"] if f["code"] == "duplicate_observed")
        self.assertEqual([e["raw_cell"]["raw_record_end_line"] for e in duplicate["evidence"]], [3, 5])
        self.assertNotIn("import_provenance", old)
        self.assertTrue(all("raw_cell" not in e for f in old["issues"] for e in f["evidence"]))
        html = render_html(extended, tables)
        self.assertIn("Raw cell: record end line 3, column 4 (y)", html)
        self.assertIn("Raw cell: record end line 5, column 3 (x)", html)
        self.assertIn("Reproduced wide import", html)
        self.assertNotIn("Reproduced wide import", render_html(old, tables))

    def test_sidecar_tamper_missing_duplicate_swapped_and_type(self):
        cases = []
        for mutate in (
            lambda p: p["links"].pop(),
            lambda p: p["links"].append(copy.deepcopy(p["links"][0])),
            lambda p: p["links"].reverse(),
            lambda p: p["links"][0].__setitem__("raw_column_index", 4),
            lambda p: p["links"][0].__setitem__("raw_record_number", True),
            lambda p: p["links"][0].__setitem__("raw_well", "A02"),
            lambda p: p["source"].__setitem__("file", "other.csv"),
            lambda p: p["normalized"].__setitem__("sha256", "0" * 64),
        ):
            candidate = copy.deepcopy(self.prov)
            mutate(candidate)
            cases.append(candidate)
        for i, candidate in enumerate(cases):
            with self.subTest(i=i):
                self.write_sidecar(candidate)
                with self.assertRaisesRegex(InputError, "sidecar differs"):
                    self.verified()

    def test_source_change_even_if_normalized_bytes_unchanged(self):
        self.raw.write_bytes(self.raw.read_bytes().replace(b"other", b"edited"))
        with self.assertRaisesRegex(InputError, "sidecar differs"):
            self.verified()

    def test_manifest_change_even_if_semantically_equal(self):
        self.manifest.write_bytes(self.manifest.read_bytes() + b"\n")
        with self.assertRaisesRegex(InputError, "sidecar differs"):
            self.verified()

    def test_observed_change_and_size_mismatch(self):
        with self.assertRaisesRegex(InputError, "plate sizes differ"):
            self.verified(size=384)
        self.observed.write_bytes(self.observed.read_bytes().replace(b",0,", b",1,"))
        with self.assertRaisesRegex(InputError, "audited observed snapshot"):
            self.verified()

    def test_invalid_json_duplicate_keys_and_nonfinite_numbers(self):
        for payload in (b'{"schema":"a","schema":"b"}', b"NaN", b"{", b"[" * 1500 + b"]" * 1500):
            with self.subTest(payload=payload[:30]):
                self.sidecar.write_bytes(payload)
                with self.assertRaisesRegex(InputError, "import provenance"):
                    self.verified()

    def test_cli_formats_and_exit_codes(self):
        for fmt in ("json", "html", "text"):
            with self.subTest(fmt=fmt):
                result = subprocess.run(self.command(fmt), capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                if fmt == "json":
                    self.assertEqual(json.loads(result.stdout)["schema"], "plateaudit.report.v2")
                else:
                    self.assertIn("Raw cell: record end line 3, column 4", result.stdout)
        result = subprocess.run(self.command()[:-2], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.write_sidecar({})
        result = subprocess.run(self.command("html"), capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("import provenance", result.stderr)

    def test_clean_audit_still_verifies_all_cells(self):
        cfg = copy.deepcopy(CONFIG)
        self.manifest.write_bytes(dump(cfg))
        self.raw.write_bytes(b"well,x,y\nA1,0,1\n")
        data, metadata = normalize_wide(self.raw.read_bytes(), self.manifest.read_bytes(),
                                        source_name=self.raw.name, manifest_name=self.manifest.name)
        self.observed.write_bytes(data)
        self.write_sidecar(metadata)
        self.plan.write_text("run_id,plate_id,well,sample_id,channel,read_index\nR,P2,A01,S,x,1\nR,P2,A01,S,y,1\n")
        self.execution.write_text("run_id,plate_id,well,sample_id,status\nR,P2,A01,S,success\n")
        result = subprocess.run(self.command(), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["issues"], [])
        self.assertEqual(len(report["import_provenance"]["links"]), 2)
        metadata["links"].pop()
        self.write_sidecar(metadata)
        self.assertEqual(subprocess.run(self.command(), capture_output=True).returncode, 2)

    def test_raw_column_and_file_names_escaped_in_html(self):
        cfg = copy.deepcopy(CONFIG)
        cfg["measurements"][0]["column"] = "<script>"
        self.manifest.write_bytes(dump(cfg))
        self.raw.write_bytes(b"well,<script>,y\nA1,0,\n")
        data, metadata = normalize_wide(self.raw.read_bytes(), self.manifest.read_bytes(),
                                        source_name=self.raw.name, manifest_name=self.manifest.name)
        self.observed.write_bytes(data)
        self.write_sidecar(metadata)
        extended, _, tables = self.verified()
        html = render_html(extended, tables)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)


if __name__ == "__main__":
    unittest.main()
