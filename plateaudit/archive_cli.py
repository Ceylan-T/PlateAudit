"""Seal and verify an explicit archive of normalized CSV snapshots offline."""
import argparse
import json
import os
from pathlib import Path
import stat
import sys

from .audit import InputError, SHAPES

MAX_MANIFEST_BYTES = 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError("duplicate archive manifest field")
        result[key] = value
    return result


def _constant(value):
    raise InputError("nonfinite archive manifest value")


def load_manifest(path):
    """Read a bounded regular manifest without accepting duplicate JSON fields."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise InputError("manifest must be a regular file")
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise InputError("archive manifest exceeds 1 MiB")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=_constant)
    except InputError:
        raise
    except (ValueError, RecursionError) as exc:
        raise InputError("invalid archive manifest JSON") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("seal", help="write a manifest to stdout for supplied triples")
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--triple", required=True, action="append", nargs=3,
                   metavar=("PLAN", "EXECUTION", "OBSERVED"),
                   help="three relative POSIX CSV paths; repeat for more snapshots")
    p.add_argument("--plate-size", type=int, choices=SHAPES, default=96)
    p = commands.add_parser("verify", help="verify archived bytes against a manifest")
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--format", choices=("json", "html"), default="json")
    args = parser.parse_args(argv)
    from .archive import seal, verify
    try:
        if args.command == "seal":
            report = seal(args.root, args.triple, plate_size=args.plate_size)
            output = json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False)
            if len(output) + 1 > MAX_MANIFEST_BYTES:
                raise InputError("sealed archive manifest exceeds 1 MiB")
            code = 0
        else:
            manifest = load_manifest(args.manifest)
            report = verify(args.root, manifest)
            if args.format == "html":
                from .archive_report import render_html
                output = render_html(report)
            else:
                output = json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False)
            code = 0 if report["status"] == "matching" else 1
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    print(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
