"""Snapshot comparison tests, including actual module entry point."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from plateaudit.audit import InputError, audit_with_rows
from plateaudit.compare import compare_snapshots, render_html
from plateaudit.provenance import attach_verified_provenance
from plateaudit.normalize import normalize_wide

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("plan", "execution", "observed")


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.before = self.root / "baseline"
        self.after = self.root / "current"
        shutil.copytree(ROOT / "examples/clean", self.before)
        shutil.copytree(self.before, self.after)

    def load(self, root):
        return audit_with_rows(*(root / (role + ".csv") for role in ROLES))

    def compare(self):
        return compare_snapshots(*self.load(self.before), *self.load(self.after))

    def replace(self, role, old, new, *, root=None):
        path = (root or self.after) / (role + ".csv")
        path.write_text(path.read_text().replace(old, new), encoding="utf-8")

    def command(self):
        cmd = [sys.executable, "-m", "plateaudit", "compare"]
        for prefix, root in (("baseline-", self.before), ("", self.after)):
            for role in ROLES:
                cmd.extend(["--" + prefix + role, str(root / (role + ".csv"))])
        return cmd

    def test_alias_and_reorder(self):
        for role in ROLES:
            path = self.after / (role + ".csv")
            lines = path.read_text().splitlines()
            path.write_text("\n".join([lines[0]] + list(reversed(lines[1:]))) + "\n")
        self.replace("plan", "A01", "a1")
        self.replace("observed", ",x,1,", ",x,001,")
        report = self.compare()
        self.assertEqual(report["status"], "identical")
        self.assertNotEqual(report["baseline"]["inputs"], report["current"]["inputs"])

    def test_same_number_different_text(self):
        self.replace("observed", ",0,S1", ",0.000,S1")
        result = self.compare()
        self.assertEqual(result["differences"][0]["changes"], ["representation_changed"])
        self.replace("observed", ",0.000,S1", ",,S1")
        result = self.compare()
        self.assertEqual(result["differences"][0]["changes"], ["value_changed"])
        self.assertTrue(any(d["code"] == "blank_read" for d in result["issue_deltas"]))

    def test_extreme_decimal_precision(self):
        self.replace("observed", ",0,S1", ",1e100000,S1", root=self.before)
        self.replace("observed", ",0,S1", ",10e99999,S1")
        self.assertEqual(self.compare()["differences"][0]["changes"], ["representation_changed"])
        self.replace("observed", ",10e99999,S1", ",11e99999,S1")
        self.assertEqual(self.compare()["differences"][0]["changes"], ["value_changed"])

    def test_metadata_and_ambiguity(self):
        self.replace("execution", "S1,success", "S9,failed")
        self.assertEqual(self.compare()["differences"][0]["changes"],
                         ["sample_changed", "status_changed"])
        self.replace("observed", "R,P1,a1,x,1,0,S1", "R,P1,a1,x,1,0,S1\nR,P1,A01,x,01,2,S1")
        d = next(d for d in self.compare()["differences"] if d["role"] == "observed")
        self.assertEqual(d["changes"], ["ambiguous_key"])
        self.assertEqual(len(d["current"]), 2)
        self.assertEqual([r["evidence"]["line"] for r in d["current"]], [2, 3])

    def test_separate_plate_run(self):
        self.replace("observed", "R,P1", "R,P2")
        d = [d for d in self.compare()["differences"] if d["role"] == "observed"]
        self.assertEqual([r["changes"] for r in d], [["removed"], ["added"]])
        self.replace("observed", "R,P2", "R2,P1")
        d = [d for d in self.compare()["differences"] if d["role"] == "observed"]
        self.assertEqual([r["changes"] for r in d], [["removed"], ["added"]])

    def test_verified_provenance_changes(self):
        raw = ROOT / "examples/wide/source.csv"
        manifest = ROOT / "examples/wide/manifest.json"
        side = self.root / "sidecar.json"
        normalized, sidecar = normalize_wide(raw.read_bytes(), manifest.read_bytes(),
                                             source_name=raw.name, manifest_name=manifest.name)
        (self.after / "observed.csv").write_bytes(normalized)
        side.write_text(json.dumps(sidecar))
        report, rows = self.load(self.after)
        report = attach_verified_provenance(report, rows, side, raw, manifest)
        result = compare_snapshots(*self.load(self.before), report, rows)
        self.assertTrue(result["current"]["provenance_reproduced"])
        changed = [v for d in result["differences"] for v in d["current"] if d["role"] == "observed"]
        self.assertTrue(changed)
        self.assertTrue(all("raw_cell" in v["evidence"] for v in changed))

    def test_cli_and_html_escaping(self):
        cmd = self.command()
        r = subprocess.run(cmd, capture_output=True, check=True, text=True)
        self.assertEqual(json.loads(r.stdout)["status"], "identical")
        self.replace("observed", ",0,S1", ",1,<script>alert(1)</script>")
        r = subprocess.run(cmd + ["--format", "html"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("&lt;script&gt;", r.stdout)
        self.assertNotIn("<script>alert(1)</script>", r.stdout)
        self.replace("observed", ",1,<script>", ",nan,<script>")
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")

    def test_incompatible_geometry(self):
        before, rows = self.load(self.before)
        current, after = self.load(self.after)
        current["plate_size"] = 384
        with self.assertRaises(InputError):
            compare_snapshots(before, rows, current, after)
