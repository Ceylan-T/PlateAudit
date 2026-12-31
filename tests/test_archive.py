"""Offline archive round trips, malformed manifests and file-identity tests."""
import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from plateaudit.audit import InputError
from plateaudit.archive import seal, verify


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
TRIPLE = ("clean/plan.csv", "clean/execution.csv", "clean/observed.csv")
WRONG = ("wrong-plate/plan.csv", "wrong-plate/execution.csv", "wrong-plate/observed.csv")


class ExistingArchiveTests(unittest.TestCase):
    def test_actual_synthetic_fixture_round_trip(self):
        manifest = seal(EXAMPLES, [TRIPLE, WRONG])
        self.assertEqual(manifest["schema"], "plateaudit.archive-manifest.v1")
        self.assertEqual(manifest["plate_size"], 96)
        self.assertEqual(len(manifest["snapshots"]), 2)
        self.assertEqual(len(manifest["files"]), 6)
        for f in manifest["files"]:
            raw = (EXAMPLES / f["path"]).read_bytes()
            self.assertEqual(f["size"], len(raw))
            self.assertEqual(f["sha256"], sha256(raw).hexdigest())
        report = verify(EXAMPLES, manifest)
        self.assertEqual(report["schema"], "plateaudit.archive-verification.v1")
        self.assertEqual(report["status"], "matching")
        self.assertEqual(report["counts"], {"matching":6,"missing":0,"mismatched":0})
        self.assertTrue(all(s["status"] == "matching" for s in report["snapshots"]))

    def test_reused_same_role_file(self):
        manifest = seal(EXAMPLES, [TRIPLE, (TRIPLE[0], TRIPLE[1], WRONG[2])])
        self.assertEqual(len(manifest["files"]), 4)
        self.assertEqual(verify(EXAMPLES, manifest)["counts"]["matching"], 4)
        self.assertEqual(len(manifest["snapshots"]), 2)

    def test_malformed_manifest_refused(self):
        original = seal(EXAMPLES, [TRIPLE])
        changes = [
            lambda m: m.update(schema="unknown"),
            lambda m: m.update(plate_size=True),
            lambda m: m.update(unexpected_field="x"),
            lambda m: m["files"].append(copy.deepcopy(m["files"][0])),
            lambda m: m["files"].pop(),
            lambda m: m["files"][0].update(sha256="0"),
            lambda m: m["files"][0].update(size=-1),
            lambda m: m["files"][0].update(size=True),
            lambda m: m["snapshots"][0].update(plan="../plan.csv"),
            lambda m: m["snapshots"][0].update(observed=TRIPLE[0]),
            lambda m: m["files"][0].update(path="/absolute"),
        ]
        for mutate in changes:
            manifest = copy.deepcopy(original)
            mutate(manifest)
            with self.subTest(mutation=mutate), self.assertRaises(InputError):
                verify(EXAMPLES, manifest)

    def test_unsafe_relative_paths_and_cross_role_reuse(self):
        for invalid in ("../plan.csv","/plan.csv","clean/../clean/plan.csv",
                        "clean//plan.csv","./clean/plan.csv","clean\\plan.csv"):
            with self.subTest(invalid=invalid), self.assertRaises(InputError):
                seal(EXAMPLES, [(invalid, TRIPLE[1], TRIPLE[2])])
        with self.assertRaises(InputError):
            seal(EXAMPLES, [TRIPLE,(TRIPLE[1],TRIPLE[0],WRONG[2])])


class RelocatedArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.first = self.root / "first"
        self.second = self.root / "relocated"
        shutil.copytree(EXAMPLES / "clean", self.first / "clean")
        self.manifest = seal(self.first, [TRIPLE])
        shutil.copytree(self.first, self.second)

    def test_relocation_and_changed_missing_files(self):
        before = copy.deepcopy(self.manifest)
        self.assertEqual(verify(self.second, self.manifest)["status"], "matching")
        # Make a same-size edit so SHA-256, not just file length, must detect it.
        obs = self.second / TRIPLE[2]
        data = obs.read_bytes()
        index = data.index(b",0,")
        obs.write_bytes(data[:index] + b",9," + data[index+3:])
        (self.second / TRIPLE[1]).unlink()
        report = verify(self.second, self.manifest)
        self.assertEqual(report["status"], "differences")
        self.assertEqual(report["counts"], {"matching":1,"missing":1,"mismatched":1})
        self.assertEqual(report["snapshots"][0]["status"], "differences")
        rows = {row["path"]:row for row in report["files"]}
        self.assertEqual(rows[TRIPLE[2]]["actual_size"], rows[TRIPLE[2]]["expected_size"])
        self.assertNotEqual(rows[TRIPLE[2]]["actual_sha256"], rows[TRIPLE[2]]["expected_sha256"])
        self.assertIsNone(rows[TRIPLE[1]]["actual_sha256"])
        self.assertEqual(self.manifest, before)
        self.assertEqual(verify(self.first, self.manifest)["status"], "matching")

    def test_missing_source_seal_refused(self):
        (self.second / TRIPLE[0]).unlink()
        with self.assertRaises(InputError):
            seal(self.second, [TRIPLE])

    def test_unclaimed_extra_files_do_not_change_manifest_verification(self):
        (self.second / "unclaimed.txt").write_text("unrelated synthetic bytes")
        self.assertEqual(verify(self.second, self.manifest)["status"], "matching")
        self.assertEqual(seal(self.second, [TRIPLE]), self.manifest)

    def test_symlink_leaf_or_directory_refused(self):
        if not hasattr(os,"symlink"):
            self.skipTest("no symlink support")
        target = self.second / TRIPLE[2]
        target.unlink()
        try:
            target.symlink_to(self.first / TRIPLE[2])
        except OSError:
            self.skipTest("symlink creation unavailable")
        for action in (lambda: seal(self.second,[TRIPLE]), lambda: verify(self.second,self.manifest)):
            with self.assertRaises(InputError):
                action()
        shutil.rmtree(self.second / "clean")
        (self.second / "clean").symlink_to(self.first / "clean", target_is_directory=True)
        with self.assertRaises(InputError):
            verify(self.second,self.manifest)

    def test_hardlink_alias_refused(self):
        target = self.second / TRIPLE[2]
        target.unlink()
        try:
            os.link(self.first / TRIPLE[2], target)
        except OSError:
            self.skipTest("hardlink creation unavailable")
        for action in (lambda: seal(self.second,[TRIPLE]), lambda: verify(self.second,self.manifest)):
            with self.assertRaises(InputError):
                action()

    def test_public_cli(self):
        command = [sys.executable,"-m","plateaudit","archive"]
        manifest = self.root / "manifest.json"
        p = subprocess.run(command + ["seal","--root",str(self.first),"--triple",*TRIPLE],
                           capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)
        obj = json.loads(p.stdout)
        manifest.write_text(p.stdout,encoding="utf-8")
        self.assertEqual(obj,self.manifest)
        cmd = command + ["verify","--root",str(self.second),"--manifest",str(manifest)]
        p = subprocess.run(cmd,capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"],"matching")
        p = subprocess.run(cmd+["--format","html"],capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn("<html",p.stdout.lower())
        (self.second / TRIPLE[2]).write_bytes(b"changed")
        p = subprocess.run(cmd,capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"],"differences")
        manifest.write_text('{"schema":"a","schema":"b"}',encoding="utf-8")
        p = subprocess.run(cmd,capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,2)
        self.assertFalse(p.stdout)
