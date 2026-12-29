"""Acceptance tests for independent source identity and raw-cell lineage."""
import copy
import csv
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from plateaudit.audit import InputError, audit
from plateaudit.normalize import normalize_wide

RAW = b"well,x,y\nA01,0,\nA02,7,9\n"
CONFIG = {
    "schema": "plateaudit.wide-import.v1",
    "plate_size": 96,
    "identity": {"run_id": {"value": "R"}, "plate_id": {"value": "P2"}},
    "well_column": "well",
    "measurements": [{"column": "x", "channel": "x", "read_index": 1},
                     {"column": "y", "channel": "y", "read_index": 1}],
}


def dump(config):
    return json.dumps(config).encode()


def rows(data):
    return list(csv.DictReader(io.StringIO(data.decode())))


class NormalizeTests(unittest.TestCase):
    def test_independent_manifest_identity_and_blank_zero(self):
        data, sidecar = normalize_wide(RAW, dump(CONFIG))
        observed = rows(data)
        self.assertEqual(len(observed), 4)
        self.assertEqual([r["value"] for r in observed], ["0", "", "7", "9"])
        self.assertEqual([r["plate_id"] for r in observed], ["P2"] * 4)
        self.assertTrue(all(r["sample_id"] == "" for r in observed))
        self.assertEqual(sidecar["source"]["sha256"], hashlib.sha256(RAW).hexdigest())
        self.assertEqual(sidecar["normalized"]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(sidecar["links"][0]["identity_origin"]["plate_id"]["origin"], "manifest")
        self.assertEqual([x["normalized_record_end_line"] for x in sidecar["links"]], [2, 3, 4, 5])
        self.assertEqual([x["raw_record_end_line"] for x in sidecar["links"]], [2, 2, 3, 3])
        self.assertEqual([x["raw_column_index"] for x in sidecar["links"]], [2, 3, 2, 3])
        self.assertEqual([x["raw_column"] for x in sidecar["links"]], ["x", "y", "x", "y"])

    def test_missing_identity_rejected(self):
        for spec in ({}, {"run_id": {"value": "R"}}, {"run_id": {"value": "R"}, "plate_id": {}}):
            config = copy.deepcopy(CONFIG)
            config["identity"] = spec
            with self.subTest(spec=spec), self.assertRaises(InputError):
                normalize_wide(RAW, dump(config))

    def test_source_identity_and_explicit_agreement(self):
        config = copy.deepcopy(CONFIG)
        config["identity"] = {"run_id": {"column": "run"}, "plate_id": {"column": "plate", "value": "P2"}}
        config["sample_column"] = "sample"
        raw = b"run,plate,well,sample,x,y\nR,P2,A01,S1,0,\n"
        data, sidecar = normalize_wide(raw, dump(config))
        self.assertEqual(rows(data)[0]["sample_id"], "S1")
        origin = sidecar["links"][0]["identity_origin"]
        self.assertEqual(origin["run_id"], {"origin": "export", "column": "run", "column_index": 1})
        self.assertIs(origin["plate_id"]["manifest_value_agrees"], True)
        with self.assertRaisesRegex(InputError, "conflicts"):
            normalize_wide(raw.replace(b"P2", b"P1"), dump(config))
        with self.assertRaises(InputError):
            normalize_wide(raw.replace(b"R,P2", b"R,"), dump(config))

    def test_mapping_order_does_not_change_output_locations(self):
        config = copy.deepcopy(CONFIG)
        config["measurements"].reverse()
        data1, side1 = normalize_wide(RAW, dump(CONFIG))
        data2, side2 = normalize_wide(RAW, dump(config))
        self.assertEqual(data1, data2)
        self.assertEqual(side1["links"], side2["links"])
        self.assertNotEqual(side1["manifest"]["sha256"], side2["manifest"]["sha256"])

    def test_unknown_duplicate_ambiguous_and_unclaimed_columns(self):
        for mappings in [
            [{"column": "z", "channel": "x", "read_index": 1}, CONFIG["measurements"][1]],
            [CONFIG["measurements"][0], CONFIG["measurements"][0]],
            [CONFIG["measurements"][0], {"column": "y", "channel": "x", "read_index": 1}],
            [CONFIG["measurements"][0]],
        ]:
            config = copy.deepcopy(CONFIG)
            config["measurements"] = mappings
            with self.subTest(mappings=mappings), self.assertRaises(InputError):
                normalize_wide(RAW, dump(config))
        with self.assertRaises(InputError):
            normalize_wide(b"well,x,x\nA01,0,1\n", dump(CONFIG))

    def test_raw_physical_line_and_logical_record_are_distinct(self):
        config = copy.deepcopy(CONFIG)
        config["ignore_columns"] = ["comment"]
        raw = b'well,comment,x,y\nA01,"two\nlines",0,\n\nA02,other,7,9\n'
        _, sidecar = normalize_wide(raw, dump(config))
        self.assertEqual([x["raw_record_number"] for x in sidecar["links"]], [1, 1, 2, 2])
        self.assertEqual([x["raw_record_end_line"] for x in sidecar["links"]], [3, 3, 5, 5])
        self.assertEqual([x["raw_column_index"] for x in sidecar["links"]], [3, 4, 3, 4])

    def test_wrong_plate_remains_detectable(self):
        config = copy.deepcopy(CONFIG)
        config["measurements"] = [CONFIG["measurements"][0]]
        config["ignore_columns"] = ["y"]
        raw = b"well,x,y\nA01,0,\n"
        data, _ = normalize_wide(raw, dump(config))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan = root / "plan.csv"
            execution = root / "execution.csv"
            observations = root / "observed.csv"
            plan.write_text("run_id,plate_id,well,sample_id,channel,read_index\nR,P1,A01,S,x,1\n")
            execution.write_text("run_id,plate_id,well,sample_id,status\nR,P1,A01,S,success\n")
            observations.write_bytes(data)
            report = audit(plan, execution, observations)
            self.assertEqual({x["code"] for x in report["issues"]},
                             {"missing_read", "unplanned_read", "read_without_receipt"})
            # A known incorrect plan-fill implementation would hide the mismatch.
            wrong_config = copy.deepcopy(config)
            wrong_config["identity"]["plate_id"]["value"] = "P1"
            bad, _ = normalize_wide(raw, dump(wrong_config))
            observations.write_bytes(bad)
            self.assertEqual(audit(plan, execution, observations)["issue_count"], 0)

    def test_invalid_manifest_numbers_and_raw_values(self):
        for size in (True, [], 97):
            cfg = copy.deepcopy(CONFIG)
            cfg["plate_size"] = size
            with self.subTest(size=size), self.assertRaises(InputError):
                normalize_wide(RAW, dump(cfg))
        for raw in (b"well,x,y\nQ01,0,1\n", b"well,x,y\nA01,NaN,1\n",
                    b"well,x,y\nA01,0\n", b"well,x,y\n"):
            with self.subTest(raw=raw), self.assertRaises(InputError):
                normalize_wide(raw, dump(CONFIG))
        with self.assertRaises(InputError):
            normalize_wide(RAW, b'{"schema":"a","schema":"b"}')
        with self.assertRaises(InputError):
            normalize_wide(RAW, b"[" * 1500 + b"]" * 1500)

    def test_real_cli_no_overwrite_and_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw = root / "wide.csv"
            manifest = root / "manifest.json"
            out = root / "out"
            raw.write_bytes(RAW)
            manifest.write_bytes(dump(CONFIG))
            cmd = [sys.executable, "-m", "plateaudit", "normalize-wide", "--input", str(raw),
                   "--manifest", str(manifest), "--out-dir", str(out)]
            good = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(good.returncode, 0, good.stderr)
            data = (out / "observed.csv").read_bytes()
            provenance = json.loads((out / "provenance.json").read_bytes())
            self.assertEqual(provenance["normalized"]["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(raw.read_bytes(), RAW)
            self.assertEqual(manifest.read_bytes(), dump(CONFIG))
            second = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(second.returncode, 2)
            self.assertEqual((out / "observed.csv").read_bytes(), data)
            bad_out = root / "bad"
            manifest.write_bytes(b"{}")
            cmd[-1] = str(bad_out)
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)
            self.assertFalse(bad_out.exists())


if __name__ == "__main__":
    unittest.main()
