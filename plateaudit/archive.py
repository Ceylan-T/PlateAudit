"""Portable, read-only file fixity for explicitly declared CSV snapshots."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

from .audit import InputError, SHAPES, read_table
from .archive_io import read_root_files, validate_relative

SCHEMA = "plateaudit.archive-manifest.v1"
VERIFICATION = "plateaudit.archive-verification.v1"
ROLES = ("plan", "execution", "observed")
MAX_TRIPLES = 64
MAX_BYTES = 64 * 1024 * 1024
MAX_RECORDS = 100_000


def _shape(plate_size):
    if type(plate_size) is not int or plate_size not in SHAPES:
        raise InputError("unsupported plate size")


def _keys(value, expected, label):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise InputError(f"invalid {label} fields")


def _paths(snapshots):
    if not isinstance(snapshots, list) or not 1 <= len(snapshots) <= MAX_TRIPLES:
        raise InputError("archive requires 1 to 64 snapshots")
    result = {}
    for snapshot in snapshots:
        _keys(snapshot, ROLES, "snapshot")
        for role in ROLES:
            path = validate_relative(snapshot[role])
            if path in result and result[path] != role:
                raise InputError("one path cannot be assigned to multiple roles")
            result[path] = role
    return result


def _manifest_files(manifest):
    _keys(manifest, ("schema", "plate_size", "snapshots", "files"), "manifest")
    if manifest["schema"] != SCHEMA:
        raise InputError("unsupported archive manifest schema")
    _shape(manifest["plate_size"])
    referenced = _paths(manifest["snapshots"])
    entries = manifest["files"]
    if not isinstance(entries, list) or len(entries) != len(referenced):
        raise InputError("manifest file count does not match referenced paths")
    files = {}
    total = 0
    for entry in entries:
        _keys(entry, ("path", "size", "sha256"), "file")
        path = validate_relative(entry["path"])
        if path not in referenced or path in files:
            raise InputError("duplicate or unreferenced file in manifest")
        size, digest = entry["size"], entry["sha256"]
        if type(size) is not int or not 0 <= size <= MAX_BYTES:
            raise InputError("invalid declared file size")
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise InputError("invalid SHA-256")
        total += size
        if total > MAX_BYTES:
            raise InputError("declared sizes exceed 64 MiB")
        files[path] = entry
    return files


def seal(root, triples, plate_size=96):
    """Return an exact manifest of validated CSV bytes; write nothing.

    Reads each unique file once. A captured set is not an atomic filesystem
    snapshot: exports should be complete and stable before sealing.
    """
    _shape(plate_size)
    snapshots = []
    for triple in triples:
        if len(snapshots) >= MAX_TRIPLES:
            raise InputError("archive supports at most 64 snapshots")
        if not isinstance(triple, (tuple, list)) or len(triple) != 3:
            raise InputError("each triple requires relative plan, execution, observed paths")
        snapshots.append(dict(zip(ROLES, triple)))
    referenced = _paths(snapshots)
    raw_files = read_root_files(root, sorted(referenced), max_bytes=MAX_BYTES)
    entries = []
    total_records = 0
    for path, role in sorted(referenced.items()):
        raw = raw_files[path]
        if raw is None:
            raise InputError(f"missing required archive file: {path}")
        rows, metadata = read_table(Path(path), role, plate_size, raw=raw)
        if role == "plan" and not rows:
            raise InputError("plan must contain at least one expected measurement")
        total_records += len(rows)
        if total_records > MAX_RECORDS:
            raise InputError("archive exceeds 100,000 records")
        entries.append({"path": path, "size": len(raw), "sha256": metadata["sha256"]})
    return {"schema": SCHEMA, "plate_size": plate_size,
            "snapshots": snapshots, "files": entries}


def verify(root, manifest):
    """Verify byte sizes and SHA-256 against a supplied manifest.

    Evidence is relative to the selected manifest, not authenticity proof.
    Does not parse current CSV or infer data validity. Extra files ignored.
    """
    expected = _manifest_files(manifest)
    raw_files = read_root_files(root, sorted(expected), max_bytes=MAX_BYTES)
    files, statuses = [], {}
    for path, entry in sorted(expected.items()):
        raw = raw_files[path]
        actual_size = len(raw) if raw is not None else None
        actual_sha256 = sha256(raw).hexdigest() if raw is not None else None
        status = ("missing" if raw is None else "matching"
                  if actual_size == entry["size"] and actual_sha256 == entry["sha256"]
                  else "mismatched")
        statuses[path] = status
        files.append({
            "path": path, "status": status,
            "expected_size": entry["size"], "actual_size": actual_size,
            "expected_sha256": entry["sha256"], "actual_sha256": actual_sha256,
        })
    snapshots = [
        {"position": index, **snapshot,
         "status": "matching" if all(statuses[snapshot[role]] == "matching" for role in ROLES)
                   else "differences"}
        for index, snapshot in enumerate(manifest["snapshots"], 1)
    ]
    c = Counter(statuses.values())
    return {"schema": VERIFICATION,
            "status": "differences" if c["missing"] or c["mismatched"] else "matching",
            "files": files, "snapshots": snapshots,
            "counts": {key: c[key] for key in ("matching", "missing", "mismatched")}}
