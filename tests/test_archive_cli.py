"""Synthetic archive CLI flow, strict manifest parser, and path safety."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from plateaudit.archive_cli import load_manifest
from plateaudit.audit import InputError

ROOT = Path(__file__).resolve().parents[1]


class ArchiveCLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.root = self.directory / "archive"
        shutil.copytree(ROOT / "examples" / "clean", self.root)
        self.manifest = self.directory / "manifest.json"

    def run_archive(self, *args):
        return subprocess.run([sys.executable, "-m", "plateaudit", "archive",
                               *map(str, args)],
                              cwd=ROOT, capture_output=True, timeout=15)

    def seal(self):
        r = self.run_archive("seal", "--root", self.root, "--triple", "plan.csv",
                             "execution.csv", "observed.csv")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.manifest.write_bytes(r.stdout)
        return json.loads(r.stdout)

    def check(self, *args):
        return self.run_archive("verify", "--root", self.root, "--manifest", self.manifest, *args)

    def test_exact_round_trip_and_tamper(self):
        self.seal()
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "matching")
        h = self.check("--format", "html")
        self.assertEqual(h.returncode, 0, h.stderr)
        self.assertIn(b"<html", h.stdout.lower())
        p = self.root/"observed.csv"
        p.write_bytes(p.read_bytes()+b"\n")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "differences")

    def test_invalid_manifest_and_traversal(self):
        for text in ('{"schema":"a","schema":"b"}', '{"schema":Infinity}', "{}", "not json"):
            with self.subTest(text=text):
                self.manifest.write_text(text)
                r = self.check()
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertFalse(r.stdout)
        r = self.run_archive("seal", "--root", self.root, "--triple", "../outside",
                             "execution.csv", "observed.csv")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(r.stdout)

    def test_manifest_actual_read_cap_and_type(self):
        self.manifest.write_bytes(b'{"a":1}')
        with patch("plateaudit.archive_cli.MAX_MANIFEST_BYTES", 3), self.assertRaises(InputError):
            load_manifest(self.manifest)
        with self.assertRaises((InputError, OSError)):
            load_manifest(self.root)

    def test_cli_help(self):
        r = self.run_archive("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"seal", r.stdout)
