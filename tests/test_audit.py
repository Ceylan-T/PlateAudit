import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from plateaudit.audit import InputError, REQUIRED, audit, normalize_well


def plan(plate="P1", well="A01", sample="S1", channel="x", index="1", run="R"):
    return (run, plate, well, sample, channel, index)


def receipt(plate="P1", well="A01", sample="S1", status="success", run="R"):
    return (run, plate, well, sample, status)


def read(plate="P1", well="A01", channel="x", index="1", value="0", sample="S1", run="R"):
    return (run, plate, well, channel, index, value, sample)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def files(self, plans, receipts, reads):
        paths = []
        for role, rows in zip(REQUIRED, (plans, receipts, reads)):
            file = self.folder / (role + ".csv")
            fields = REQUIRED[role] + (("sample_id",) if role == "observed" else ())
            with file.open("w", encoding="utf8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(fields)
                writer.writerows(rows)
            paths.append(file)
        return paths

    def codes(self, plans, receipts, reads):
        self.report = audit(*self.files(plans, receipts, reads))
        return {x["code"] for x in self.report["issues"]}

    def test_alias_and_true_zero(self):
        self.assertEqual(self.codes([plan(well="a1")], [receipt()], [read(value="0")]), set())

    def test_multiple_plates(self):
        self.assertEqual(self.codes([plan(), plan(plate="P2", sample="S2")],
                                   [receipt(), receipt(plate="P2", sample="S2")],
                                   [read(), read(plate="P2", sample="S2", value="7")]), set())

    def test_multiple_runs(self):
        self.assertEqual(self.codes([plan(), plan(run="R2")],
                                   [receipt(), receipt(run="R2")],
                                   [read(), read(run="R2")]), set())

    def test_multiple_channels_and_reads(self):
        self.assertEqual(self.codes([plan(), plan(channel="y"), plan(index="2")],
                                   [receipt()], [read(), read(channel="y"), read(index="2")]), set())

    def test_normalized_duplicate_observation(self):
        self.assertEqual(self.codes([plan()], [receipt()], [read(), read(well="a1", index="01")]),
                         {"duplicate_observed"})
        evidence = self.report["issues"][0]["evidence"]
        self.assertEqual([e["original_well"] for e in evidence], ["A01", "a1"])

    def test_duplicate_plan_and_receipt(self):
        self.assertEqual(self.codes([plan(), plan(well="a1")],
                                   [receipt(), receipt(well="a1")], [read()]),
                         {"duplicate_plan", "duplicate_execution"})

    def test_success_without_read(self):
        self.assertEqual(self.codes([plan()], [receipt()], []), {"missing_read"})

    def test_explicit_skip_without_read(self):
        self.assertEqual(self.codes([plan()], [receipt(status="skipped")], []), set())

    def test_skip_with_read(self):
        self.assertEqual(self.codes([plan()], [receipt(status="skipped")], [read()]), {"read_after_skipped"})

    def test_missing_receipt(self):
        self.assertEqual(self.codes([plan()], [], []), {"missing_receipt"})
        self.assertEqual(self.codes([plan()], [], [read()]), {"missing_receipt", "read_without_receipt"})

    def test_mismatch_independent_of_value(self):
        codes = self.codes([plan()], [receipt(sample="S2")], [read(sample="S3")])
        self.assertEqual(codes, {"execution_sample_mismatch", "observed_sample_mismatch",
                                 "observed_execution_mismatch"})

    def test_blank_not_zero(self):
        self.assertEqual(self.codes([plan()], [receipt()], [read(value="")]), {"blank_read"})

    def test_wrong_plate_plausible_observation(self):
        codes = self.codes([plan()], [receipt()], [read(plate="P2", value="7")])
        self.assertEqual(codes, {"missing_read", "unplanned_read", "read_without_receipt"})
        by_code = {x["code"]: x for x in self.report["issues"]}
        self.assertEqual(by_code["missing_read"]["identity"]["plate_id"], "P1")
        self.assertEqual(by_code["unplanned_read"]["identity"]["plate_id"], "P2")

    def test_failed_execution(self):
        self.assertEqual(self.codes([plan()], [receipt(status="failed")], [read()]),
                         {"execution_failed", "read_after_failed"})

    def test_unplanned_execution(self):
        self.assertEqual(self.codes([plan()], [receipt(), receipt(plate="P2")], [read()]),
                         {"unplanned_execution"})

    def test_conflicting_plan(self):
        self.assertEqual(self.codes([plan(), plan(sample="S2", channel="y")],
                                   [receipt()], [read(), read(channel="y", sample="S2")]),
                         {"inconsistent_plan_sample", "observed_execution_mismatch"})

    def test_invalid_coordinates(self):
        for raw in ("A00", "I01", "A13", "1A", "A-1", "AA01"):
            with self.subTest(raw=raw), self.assertRaises(InputError):
                normalize_well(raw, 96)
        self.assertEqual(normalize_well("p24", 384), "P24")
        with self.assertRaises(InputError):
            normalize_well("Q01", 384)

    def test_nan_bad_status_and_index(self):
        for args in [([plan()], [receipt()], [read(value="NaN")]),
                     ([plan()], [receipt()], [read(value="1_2")]),
                     ([plan()], [receipt(status="done")], [read()]),
                     ([plan(index="0")], [receipt()], [read()])]:
            with self.subTest(args=args), self.assertRaises(InputError):
                audit(*self.files(*args))

    def test_empty_plan_rejected(self):
        with self.assertRaises(InputError):
            audit(*self.files([], [], []))

    def test_malformed_headers_and_rows(self):
        for content in ("run_id,run_id,plate_id,well,sample_id,channel,read_index\n",
                        "run_id,plate_id,well,sample_id,channel,read_index\nR,P,A1,S,x\n",
                        "run_id,plate_id,well,sample_id,channel,read_index\nR,P,A1,S,x,1,extra\n"):
            with self.subTest(content=content):
                paths = self.files([plan()], [receipt()], [read()])
                paths[0].write_text(content, encoding="utf8")
                with self.assertRaises(InputError):
                    audit(*paths)

    def test_optional_observed_sample(self):
        paths = self.files([plan()], [receipt()], [read()])
        paths[2].write_text("run_id,plate_id,well,channel,read_index,value\nR,P1,A01,x,1,0\n")
        self.assertEqual(audit(*paths)["status"], "clean")

    def test_reproducible_provenance(self):
        paths = self.files([plan()], [receipt()], [read()])
        a = audit(*paths)
        self.assertEqual(a, audit(*paths))
        self.assertEqual(len(a["inputs"]["plan"]["sha256"]), 64)
        self.assertEqual(a["inputs"]["observed"]["rows"], 1)

    def test_real_cli_exit_codes_and_read_only(self):
        def run(paths, output_format="json"):
            cmd = [sys.executable, "-m", "plateaudit", "--plan", str(paths[0]),
                   "--execution", str(paths[1]), "--observed", str(paths[2]), "--format", output_format]
            originals = [p.read_bytes() for p in paths]
            p = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(originals, [p.read_bytes() for p in paths])
            return p
        result = run(self.files([plan()], [receipt()], [read()]))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "clean")
        result = run(self.files([plan()], [receipt()], [read(plate="P2")]))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing_read", result.stdout)
        result = run(self.files([plan()], [receipt()], [read(plate="P2")]), "text")
        self.assertEqual(result.returncode, 1)
        self.assertIn("R/P1/A01/x/1", result.stdout)
        result = run(self.files([plan()], [receipt()], [read(value="infinite")]))
        self.assertEqual(result.returncode, 2)
        self.assertIn("Input error", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
