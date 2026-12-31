"""Check root containment and conservative byte bounds on synthetic files."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from plateaudit.archive_io import read_root_files, validate_relative, _supported
from plateaudit.audit import InputError


class RelativeTests(unittest.TestCase):
    def test_path_validation(self):
        self.assertEqual(validate_relative("folder/007.csv"), "folder/007.csv")
        for path in ("", "/etc/passwd", "../other", "a//b", "a/./b", "a/../b",
                     "C:/test", "a\\b", "a\x00b", "a\nb", 7):
            with self.subTest(path=path),self.assertRaises(InputError):
                validate_relative(path)


@unittest.skipUnless(_supported(), "descriptor-based no-follow access required")
class ArchiveIOTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()/"archive"
        self.root.mkdir()
        (self.root/"sub").mkdir()
        (self.root/"sub"/"one").write_bytes(b"abc")
        (self.root/"empty").touch()

    def test_exact_reads_and_absence(self):
        self.assertEqual(read_root_files(self.root,["sub/one","empty","absent/path"]),
                         {"sub/one":b"abc","empty":b"","absent/path":None})
        with self.assertRaises(InputError):
            read_root_files(self.root,["sub/one","sub/one"])

    def test_symlinks_root_and_descendants(self):
        other=self.root.parent/"other";other.mkdir()
        (other/"file").write_bytes(b"secret")
        (self.root/"link").symlink_to(other,target_is_directory=True)
        (self.root/"leaf").symlink_to(other/"file")
        (self.root/"dangling").symlink_to(other/"missing")
        for path in ("link/file","leaf","dangling"):
            with self.subTest(path=path),self.assertRaises(InputError):
                read_root_files(self.root,[path])
        with self.assertRaises(InputError):
            read_root_files(self.root/"link",["file"])

    def test_hardlink_nonregular_and_limit(self):
        os.link(self.root/"sub"/"one",self.root/"hard")
        os.mkfifo(self.root/"pipe")
        for path in ("hard","sub/one","pipe","sub"):
            with self.subTest(path=path),self.assertRaises(InputError):
                read_root_files(self.root,[path])
        (self.root/"two").write_bytes(b"ab")
        (self.root/"three").write_bytes(b"cd")
        with self.assertRaises(InputError):
            read_root_files(self.root,["two","three"],max_bytes=3)
        with patch("plateaudit.archive_io.MAX_PATHS",1),self.assertRaises(InputError):
            read_root_files(self.root,["two","three"])
        self.assertEqual(read_root_files(self.root,["two","three"],max_bytes=4),
                         {"two":b"ab","three":b"cd"})
