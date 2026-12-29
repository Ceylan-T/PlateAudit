"""Command-line entry point."""
import argparse
import json
import sys

from . import __version__
from .audit import SHAPES, InputError, audit_with_rows


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "normalize-wide":
        from .normalize import main as normalize_main
        return normalize_main(argv[1:])
    p = argparse.ArgumentParser(description="Read-only plate plan/execution/observation audit. Use normalize-wide --help for the importer.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--plan", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--observed", required=True)
    p.add_argument("--plate-size", type=int, choices=SHAPES, default=96)
    p.add_argument("--format", choices=("json", "text", "html"), default="text")
    args = p.parse_args(argv)
    try:
        report, tables = audit_with_rows(args.plan, args.execution, args.observed, args.plate_size)
    except InputError as error:
        print(f"Input error: {error}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, indent=2))
    elif args.format == "html":
        from .html_report import render_html
        print(render_html(report, tables))
    else:
        print(f"PlateAudit: {report['status']} ({report['issue_count']} findings)")
        for item in report["issues"]:
            identity = "/".join(map(str, item["identity"].values()))
            evidence = ", ".join(f"{e['source']}:{e['line']} ({e['original_well']!r})" for e in item["evidence"])
            print(f"{item['code']} {identity}: {item['message']} [{evidence}]")
    return 1 if report["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
