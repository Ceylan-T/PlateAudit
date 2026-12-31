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
    if argv and argv[0] == "compare":
        from .compare import main as compare_main
        return compare_main(argv[1:])
    if argv and argv[0] == "batch":
        from .batch import main as batch_main
        return batch_main(argv[1:])
    if argv and argv[0] == "archive":
        from .archive_cli import main as archive_main
        return archive_main(argv[1:])
    p = argparse.ArgumentParser(description="Read-only plate plan/execution/observation audit. Use normalize-wide --help for the importer, compare --help for snapshot comparison, batch --help for archive QA, or archive --help for archive byte fixity.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--plan", required=True)
    p.add_argument("--execution", required=True)
    p.add_argument("--observed", required=True)
    p.add_argument("--plate-size", type=int, choices=SHAPES, default=96)
    p.add_argument("--format", choices=("json", "text", "html"), default="text")
    p.add_argument("--provenance", help="wide-import provenance.json; requires --raw-source and --import-manifest")
    p.add_argument("--raw-source", help="original wide CSV for reproducibility check")
    p.add_argument("--import-manifest", help="original import manifest for reproducibility check")
    args = p.parse_args(argv)
    provenance_args = (args.provenance, args.raw_source, args.import_manifest)
    if any(x is not None for x in provenance_args) and not all(x is not None for x in provenance_args):
        p.error("--provenance, --raw-source and --import-manifest must be supplied together")
    try:
        report, tables = audit_with_rows(args.plan, args.execution, args.observed, args.plate_size)
        if args.provenance is not None:
            from .provenance import attach_verified_provenance
            report = attach_verified_provenance(report, tables, *provenance_args)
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
        if "import_provenance" in report:
            print("Wide import provenance reproduced from source and manifest bytes.")
        for item in report["issues"]:
            identity = "/".join(map(str, item["identity"].values()))
            evidence = ", ".join(f"{e['source']}:{e['line']} ({e['original_well']!r})" for e in item["evidence"])
            print(f"{item['code']} {identity}: {item['message']} [{evidence}]")
            for entry in item["evidence"]:
                if "raw_cell" in entry:
                    cell = entry["raw_cell"]
                    print(f"  Raw cell: record end line {cell['raw_record_end_line']}, "
                          f"column {cell['raw_column_index']} ({cell['raw_column']!r})")
    return 1 if report["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
