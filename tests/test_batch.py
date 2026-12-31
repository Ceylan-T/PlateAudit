"""Batch archival QA tests with synthetic normalized CSV only."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from plateaudit.audit import InputError, audit
from plateaudit.batch import batch_audit, render_html

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("plan", "execution", "observed")


def triple(root):
    return tuple(root / (role + ".csv") for role in ROLES)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clean = self.copy(temp.name, "clean")
        self.wrong = self.copy(temp.name, "wrong-plate")

    def copy(self, root, name):
        folder = Path(root) / name
        shutil.copytree(ROOT / "examples" / name, folder)
        return triple(folder)

    def test_overlap_and_duplicate(self):
        result = batch_audit([self.clean, self.clean, self.wrong])
        self.assertEqual([s["position"] for s in result["snapshots"]], [1, 3])
        self.assertEqual(result["skipped_repeated_imports"][0]["original_position"], 1)
        self.assertEqual(result["skipped_repeated_imports"][0]["supplied_position"], 2)
        self.assertEqual(result["overlapping_run_plates"], [
            {"run_id": "R", "plate_id": "P1", "snapshot_positions": [1, 3]},
            {"run_id": "R", "plate_id": "P2", "snapshot_positions": [1, 3]},
        ])
        baseline, wrong = result["snapshots"]
        self.assertEqual(baseline["issue_count"], 0)
        self.assertEqual(wrong["issues"], audit(*self.wrong)["issues"])
        self.assertEqual(result["total_finding_instances"], wrong["issue_count"])
        self.assertEqual(sum(result["issue_counts_by_code"].values()), wrong["issue_count"])

    def test_success_and_skips(self):
        clean = batch_audit([self.clean])["snapshots"][0]
        c = clean["coverage"]
        self.assertEqual(c["planned_measurement_identities"], 2)
        self.assertEqual(c["planned_measurements_by_receipt"]["success_receipt"], 1)
        self.assertEqual(c["planned_measurements_by_receipt"]["skipped_receipt"], 1)
        self.assertEqual(c["unique_plan_and_success_receipt_observation"],
                         {"missing": 0, "ambiguous": 0, "blank": 0, "nonblank": 1})
        plates = clean["plates"]
        self.assertEqual(plates[1]["coverage"]["unique_plan_and_success_receipt_observation"],
                         dict.fromkeys(("missing", "ambiguous", "blank", "nonblank"), 0))

    def test_missing_blank_and_ambiguity(self):
        obs = self.clean[2]
        text = obs.read_text()
        obs.write_text(text.replace(",0,S1", ",,S1"))
        c = batch_audit([self.clean])["snapshots"][0]["coverage"]
        self.assertEqual(c["unique_plan_and_success_receipt_observation"]["blank"], 1)
        obs.write_text(text.splitlines()[0] + "\n")
        c = batch_audit([self.clean])["snapshots"][0]["coverage"]
        self.assertEqual(c["unique_plan_and_success_receipt_observation"]["missing"], 1)
        obs.write_text(text + "R,P1,A01,x,01,5,S1\n")
        c = batch_audit([self.clean])["snapshots"][0]["coverage"]
        self.assertEqual(c["roles"]["observed"]["ambiguous_identity_count"], 1)
        self.assertEqual(c["unique_plan_and_success_receipt_observation"]["ambiguous"], 1)
        plan = self.clean[0]
        plan.write_text(plan.read_text() + "R,P1,a1,S1,x,01\n")
        c = batch_audit([self.clean])["snapshots"][0]["coverage"]
        self.assertEqual(c["planned_measurements_by_receipt"]["ambiguous_plan"], 1)
        self.assertEqual(c["unique_plan_and_success_receipt_observation"]["ambiguous"], 0)

    def test_receipt_coverage_and_cross_plate(self):
        e = self.clean[1]
        e.write_text(e.read_text().replace("R,P1,A01,S1,success", "R,Q,A01,S1,success"))
        c = batch_audit([self.clean])["snapshots"][0]["coverage"]
        self.assertEqual(c["planned_measurements_by_receipt"]["missing_receipt"], 1)
        self.assertEqual(c["planned_measurements_by_receipt"]["success_receipt"], 0)
        e.write_text(e.read_text().replace("R,Q", "R,P1") + "R,P1,a1,S1,success\n")
        c = batch_audit([self.clean])["snapshots"][0]["coverage"]
        self.assertEqual(c["planned_measurements_by_receipt"]["ambiguous_receipt"], 1)

    def test_html_escape_and_cli(self):
        plan = self.wrong[0]
        plan.write_text(plan.read_text().replace("R,P1", "<script>alert(1)</script>,P1"))
        report = batch_audit([self.clean, self.wrong])
        html = render_html(report)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        cmd = [sys.executable, "-m", "plateaudit", "batch", "--triple",
               *map(str, self.clean)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "clean")
        result = subprocess.run(cmd + ["--triple", *map(str, self.wrong), "--format", "html"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Archive quality dashboard", result.stdout)
        plan.write_text("bad header\n")
        result = subprocess.run(cmd + ["--triple", *map(str, self.wrong)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)

    def test_bounds(self):
        for name in ("MAX_TRIPLES", "MAX_BYTES", "MAX_RECORDS"):
            with self.subTest(name=name):
                with patch("plateaudit.batch." + name, 0):
                    with self.assertRaises(InputError):
                        batch_audit([self.clean])
        with self.assertRaises(InputError):
            batch_audit([])
