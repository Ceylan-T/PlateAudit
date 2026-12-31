"""Deterministic reconciliation of normalized CSV files; no instrument access."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

SHAPES = {96: (8, 12), 384: (16, 24)}
REQUIRED = {
    "plan": ("run_id", "plate_id", "well", "sample_id", "channel", "read_index"),
    "execution": ("run_id", "plate_id", "well", "sample_id", "status"),
    "observed": ("run_id", "plate_id", "well", "channel", "read_index", "value"),
}
STATUSES = {"success", "skipped", "failed"}
MEASUREMENT_ID = re.compile(r"[0-9]+")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
WELL = re.compile(r"([A-Za-z])([0-9]+)")


class InputError(ValueError):
    """A file is malformed, so no complete audit can be made."""


@dataclass(frozen=True)
class Row:
    source: str
    line: int
    original_well: str
    well_key: tuple[str, str, str]
    measurement: tuple[str, str, str, str, int] | None
    sample: str | None
    status: str | None = None
    value: str | None = None

    def evidence(self):
        return {"source": self.source, "line": self.line,
                "original_well": self.original_well}


def normalize_well(value: str, plate_size: int) -> str:
    """A1 and a01 denote the same well. Reject invalid coordinates."""
    if plate_size not in SHAPES:
        raise InputError(f"unsupported plate size: {plate_size}")
    m = WELL.fullmatch(value.strip())
    if not m:
        raise InputError(f"invalid well {value!r}")
    row, col = m[1].upper(), int(m[2])
    nr, nc = SHAPES[plate_size]
    if not (0 <= ord(row) - ord("A") < nr and 1 <= col <= nc):
        raise InputError(f"well {value!r} outside {plate_size}-well plate")
    return f"{row}{col:02d}"


def _required_value(row, key):
    value = row[key]
    if not value.strip() or value != value.strip() or any(not c.isprintable() for c in value):
        raise InputError(f"{key} must be nonempty without surrounding whitespace/control characters")
    return value


def read_table(path: Path, role: str, plate_size: int, *, raw: bytes | None = None):
    """Read one CSV and preserve physical-line evidence and input file digest."""
    try:
        raw = path.read_bytes() if raw is None else raw
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        fields = reader.fieldnames
        if not fields or len(set(fields)) != len(fields) or not set(REQUIRED[role]) <= set(fields):
            raise InputError(f"expected unique headers containing {', '.join(REQUIRED[role])}")
        if any(not name.strip() or name != name.strip() for name in fields):
            raise InputError("header names must be nonempty and trimmed")
        rows = []
        while True:
            line = reader.line_num + 1
            try:
                data = next(reader)
            except StopIteration:
                break
            try:
                if None in data or any(v is None for v in data.values()):
                    raise InputError("row has wrong number of fields")
                original_well = data["well"]
                wk = (_required_value(data, "run_id"), _required_value(data, "plate_id"),
                      normalize_well(original_well, plate_size))
                sample = data.get("sample_id")
                if role != "observed" or sample:
                    sample = _required_value(data, "sample_id")
                else:
                    sample = None
                measurement = None
                if role != "execution":
                    index = _required_value(data, "read_index")
                    if not MEASUREMENT_ID.fullmatch(index) or int(index) <= 0:
                        raise InputError("read_index must be a positive integer")
                    measurement = (*wk, _required_value(data, "channel"), int(index))
                status = data.get("status") if role == "execution" else None
                if role == "execution" and status not in STATUSES:
                    raise InputError("status must be success, skipped or failed")
                value = data["value"] if role == "observed" else None
                if value is not None and value.strip():
                    try:
                        valid = bool(DECIMAL.fullmatch(value)) and Decimal(value).is_finite()
                    except InvalidOperation:
                        valid = False
                    if not valid:
                        raise InputError("nonblank value must be a finite decimal")
                rows.append(Row(role, reader.line_num, original_well, wk,
                                measurement, sample, status, value))
            except (InputError, ValueError) as exc:
                raise InputError(f"CSV record ending at line {reader.line_num} (after line {line-1}): {exc}") from exc
        return rows, {"file": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                      "rows": len(rows)}
    except (OSError, UnicodeError, csv.Error, InputError) as exc:
        raise InputError(f"{role}: {exc}") from exc


def reconcile(plan: list[Row], execution: list[Row], observed: list[Row]):
    """Return deterministic issue records. Ambiguous duplicate rows never silently join."""
    groups = {}
    for role, rows in (("plan", plan), ("execution", execution), ("observed", observed)):
        index = defaultdict(list)
        for row in rows:
            key = row.well_key if role == "execution" else row.measurement
            index[key].append(row)
        groups[role] = index
    pi, ei, oi = (groups[role] for role in ("plan", "execution", "observed"))
    by_well = defaultdict(list)
    for row in plan:
        by_well[row.well_key].append(row)
    issues = []

    def issue(code, key, rows, message):
        identity = dict(zip(("run_id", "plate_id", "well", "channel", "read_index"), key))
        issues.append({"code": code, "identity": identity, "message": message,
                       "evidence": [r.evidence() for r in sorted(rows, key=lambda r: (r.source, r.line))]})

    for role, index in groups.items():
        for key, rows in index.items():
            if len(rows) > 1:
                issue("duplicate_" + role, key, rows, "Multiple rows share the same normalized identity")

    for key, plans in by_well.items():
        samples = {r.sample for r in plans}
        if len(samples) > 1:
            issue("inconsistent_plan_sample", key, plans, "One well has multiple planned samples")
        receipts = ei.get(key, [])
        if not receipts:
            issue("missing_receipt", key, plans, "No recorded execution (not an explicit skip)")
        elif len(receipts) == 1:
            receipt = receipts[0]
            if len(samples) == 1 and receipt.sample not in samples:
                issue("execution_sample_mismatch", key, plans + receipts, "Recorded sample differs from plan")
            if receipt.status == "failed":
                issue("execution_failed", key, plans + receipts, "Execution explicitly failed")

    for key, receipts in ei.items():
        if key not in by_well:
            issue("unplanned_execution", key, receipts, "Receipt has no planned well")

    for key, plans in pi.items():
        receipts = ei.get(key[:3], [])
        reads = oi.get(key, [])
        # Do not choose one of several duplicate rows.
        if len(plans) != 1 or len(receipts) != 1:
            continue
        if receipts[0].status == "success" and not reads:
            issue("missing_read", key, plans + receipts, "Successful well has no expected observation")

    for key, reads in oi.items():
        plans = pi.get(key, [])
        receipts = ei.get(key[:3], [])
        if not plans:
            issue("unplanned_read", key, reads, "Observation has no planned measurement")
        if not receipts:
            issue("read_without_receipt", key, reads, "Observation has no execution receipt")
        elif len(receipts) == 1 and receipts[0].status != "success":
            issue("read_after_" + receipts[0].status, key, receipts + reads,
                  "Observation belongs to a nonsuccessful execution; review before using")
        for read in reads:
            if not read.value.strip():
                issue("blank_read", key, [read], "Blank numeric field, not a measured zero")
            if read.sample is not None and len(plans) == 1 and read.sample != plans[0].sample:
                issue("observed_sample_mismatch", key, plans + [read], "Observed sample differs from plan")
            if read.sample is not None and len(receipts) == 1 and read.sample != receipts[0].sample:
                issue("observed_execution_mismatch", key, receipts + [read], "Observed sample differs from receipt")
    return sorted(issues, key=lambda x: (tuple(str(v) for v in x["identity"].values()),
                                        x["code"], tuple((e["source"], e["line"]) for e in x["evidence"])))


def audit_with_rows(plan_path: Path, execution_path: Path, observed_path: Path, plate_size: int = 96):
    """Read inputs once and return an audit report plus its normalized rows."""
    tables, provenance = {}, {}
    for role, path in zip(REQUIRED, (plan_path, execution_path, observed_path)):
        tables[role], provenance[role] = read_table(Path(path), role, plate_size)
    if not tables["plan"]:
        raise InputError("plan must contain at least one expected measurement")
    issues = reconcile(tables["plan"], tables["execution"], tables["observed"])
    return ({"schema": "plateaudit.report.v1", "plate_size": plate_size,
             "status": "findings" if issues else "clean", "issue_count": len(issues),
             "inputs": provenance, "issues": issues}, tables)


def audit(plan_path: Path, execution_path: Path, observed_path: Path, plate_size: int = 96):
    """Return the stable v1 report without including the parsed input data."""
    return audit_with_rows(plan_path, execution_path, observed_path, plate_size)[0]
