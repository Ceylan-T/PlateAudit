"""Explicit wide-CSV importer with independent identity and raw-cell provenance.

This tool never reads a plan or execution record. It cannot infer plate identity.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .audit import DECIMAL, SHAPES, InputError, normalize_well

OUTPUT_COLUMNS = ("run_id", "plate_id", "well", "channel", "read_index", "value", "sample_id")


def _text(value, label):
    if (not isinstance(value, str) or not value or value != value.strip()
            or any(not c.isprintable() for c in value)):
        raise InputError(f"{label} must be a nonempty, trimmed, printable string")
    return value


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise InputError("duplicate JSON manifest key")
    return obj


def _manifest(raw):
    try:
        config = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InputError(f"invalid manifest JSON: {exc}") from exc
    required = {"schema", "plate_size", "identity", "well_column", "measurements"}
    allowed = required | {"sample_column", "ignore_columns"}
    if not isinstance(config, dict) or not required <= config.keys() <= allowed:
        raise InputError("manifest missing required keys or includes unknown keys")
    if config["schema"] != "plateaudit.wide-import.v1":
        raise InputError("unknown manifest schema")
    size = config["plate_size"]
    if type(size) is not int or size not in SHAPES:
        raise InputError("plate_size must be 96 or 384")
    identity = config["identity"]
    if not isinstance(identity, dict) or set(identity) != {"run_id", "plate_id"}:
        raise InputError("independent run_id and plate_id sources are both required")
    for name, spec in identity.items():
        if not isinstance(spec, dict) or not spec or not spec.keys() <= {"column", "value"}:
            raise InputError(f"{name} must have a column, independent manifest value, or both")
        for key, value in spec.items():
            _text(value, f"{name}.{key}")
    _text(config["well_column"], "well_column")
    if "sample_column" in config:
        _text(config["sample_column"], "sample_column")
    mappings = config["measurements"]
    if not isinstance(mappings, list) or not mappings:
        raise InputError("measurements must be a nonempty mapping list")
    for item in mappings:
        if not isinstance(item, dict) or set(item) != {"column", "channel", "read_index"}:
            raise InputError("measurement mapping requires column, channel, read_index")
        _text(item["column"], "measurement column")
        _text(item["channel"], "channel")
        if type(item["read_index"]) is not int or item["read_index"] < 1:
            raise InputError("read_index must be a positive integer (not a boolean)")
    keys = [(m["channel"], m["read_index"]) for m in mappings]
    if len(set(keys)) != len(keys):
        raise InputError("duplicate channel/read_index mapping")
    ignored = config.get("ignore_columns", [])
    if not isinstance(ignored, list):
        raise InputError("ignore_columns must be a list")
    for column in ignored:
        _text(column, "ignored column")
    return config


def normalize_wide(raw: bytes, manifest: bytes, *, source_name="source.csv",
                   manifest_name="manifest.json") -> tuple[bytes, dict]:
    """Convert a wide file to observed CSV and canonical provenance metadata.

    Inputs are passed by value; the manifest is not a plan. Origin of every
    identity and raw measurement cell is recorded and no measurements are dropped.
    """
    config = _manifest(manifest)
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        if not header or len(header) != len(set(header)):
            raise InputError("source requires unique headers")
        for column in header:
            _text(column, "header")
        identity = config["identity"]
        claimed = [config["well_column"],
                   *(s["column"] for s in identity.values() if "column" in s),
                   *(m["column"] for m in config["measurements"]),
                   *config.get("ignore_columns", [])]
        if "sample_column" in config:
            claimed.append(config["sample_column"])
        if len(set(claimed)) != len(claimed):
            raise InputError("source columns must be mapped exactly once")
        if set(claimed) != set(header):
            missing = sorted(set(claimed) - set(header))
            unclaimed = sorted(set(header) - set(claimed))
            raise InputError(f"unknown mapped columns {missing}; unclaimed source columns {unclaimed}")

        index = {name: i for i, name in enumerate(header)}
        wide = sorted(config["measurements"], key=lambda m: index[m["column"]])
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(OUTPUT_COLUMNS)
        links = []
        records = 0
        for values in reader:
            if not values:  # empty physical line; recorded via reader.line_num
                continue
            records += 1
            line = reader.line_num
            if len(values) != len(header):
                raise InputError(f"source record ending line {line} has wrong number of columns")
            row = dict(zip(header, values))
            try:
                ids = {}
                origins = {}
                for name, spec in identity.items():
                    if "column" in spec:
                        resolved = _text(row[spec["column"]], name)
                        origins[name] = {"origin": "export", "column": spec["column"],
                                         "column_index": index[spec["column"]] + 1}
                        if "value" in spec:
                            if resolved != spec["value"]:
                                raise InputError(f"{name} conflicts with independent manifest value")
                            origins[name]["manifest_value_agrees"] = True
                    else:
                        resolved = spec["value"]
                        origins[name] = {"origin": "manifest", "key": f"identity.{name}.value"}
                    ids[name] = resolved
                well = normalize_well(row[config["well_column"]], config["plate_size"])
                sample = row[config["sample_column"]] if "sample_column" in config else ""
                if sample:
                    _text(sample, "sample_id")
                for mapping in wide:
                    cell = row[mapping["column"]]
                    if cell.strip():
                        try:
                            valid = bool(DECIMAL.fullmatch(cell)) and Decimal(cell).is_finite()
                        except InvalidOperation:
                            valid = False
                        if not valid:
                            raise InputError(f"measurement {mapping['column']!r} must be finite decimal or blank")
                    else:
                        # The normalized audit distinguishes blank from numeric 0;
                        # normalize whitespace-only cells to blank while preserving raw location.
                        cell = ""
                    writer.writerow((ids["run_id"], ids["plate_id"], well, mapping["channel"],
                                     mapping["read_index"], cell, sample))
                    links.append({
                        "normalized_record_end_line": len(links) + 2,
                        "raw_record_number": records,
                        "raw_record_end_line": line,
                        "raw_column": mapping["column"],
                        "raw_column_index": index[mapping["column"]] + 1,
                        "raw_well": row[config["well_column"]],
                        "identity_origin": origins,
                    })
            except (ValueError, InputError) as exc:
                raise InputError(f"source record ending at line {line}: {exc}") from exc
        if not records:
            raise InputError("source contains no data records")
    except (UnicodeError, csv.Error) as exc:
        raise InputError(f"invalid source CSV: {exc}") from exc

    data = output.getvalue().encode("utf-8")
    attribution = {
        "schema": "plateaudit.import-provenance.v1",
        "source": {"file": source_name, "sha256": hashlib.sha256(raw).hexdigest(), "data_records": records},
        "manifest": {"file": manifest_name, "sha256": hashlib.sha256(manifest).hexdigest()},
        "normalized": {"file": "observed.csv", "sha256": hashlib.sha256(data).hexdigest(), "rows": len(links)},
        "plate_size": config["plate_size"],
        "locator_convention": {"record_end_line": "1-based physical CSV record end line, including header",
                               "raw_record_number": "1-based logical nonempty data record, excluding header",
                               "raw_column_index": "1-based source column including ignored columns"},
        "links": links,
    }
    return data, attribution


def main(argv=None):
    parser = argparse.ArgumentParser(prog="plateaudit normalize-wide",
                                     description="Normalize explicit wide CSV without reading a plan.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path,
                        help="new output directory; existing paths are never overwritten")
    args = parser.parse_args(argv)
    try:
        data, provenance = normalize_wide(args.input.read_bytes(), args.manifest.read_bytes(),
                                          source_name=args.input.name, manifest_name=args.manifest.name)
        sidecar = json.dumps(provenance, ensure_ascii=True, indent=2).encode("utf-8") + b"\n"
        # No output directory exists before successful validation. mkdir is exclusive.
        args.out_dir.mkdir()
        with (args.out_dir / "observed.csv").open("xb") as f:
            f.write(data)
        with (args.out_dir / "provenance.json").open("xb") as f:
            f.write(sidecar)
    except (InputError, OSError) as exc:
        print(f"Import error: {exc}", file=sys.stderr)
        return 2
    print(f"Normalized {provenance['normalized']['rows']} observations with raw cell provenance.")
    return 0
