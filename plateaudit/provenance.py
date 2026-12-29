"""Verify a wide import by re-deriving its bytes and cell locations."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .audit import InputError
from .normalize import _object, normalize_wide


def _canonical(obj):
    # Python equality considers True == 1; compare JSON types explicitly.
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def attach_verified_provenance(report, tables, sidecar_path, raw_path, manifest_path):
    """Return an opt-in v2 report, bound to the already-audited observed snapshot.

    Recompute the whole import, rather than trusting claimed hashes or cell locators.
    File names are part of the sidecar contract, so source/manifest renames are
    rejected unless a new sidecar is explicitly generated from the renamed inputs.
    """
    sidecar_path, raw_path, manifest_path = map(Path, (sidecar_path, raw_path, manifest_path))
    try:
        sidecar_bytes = sidecar_path.read_bytes()
        claimed = json.loads(sidecar_bytes.decode("utf-8-sig"), object_pairs_hook=_object)
        raw, manifest = raw_path.read_bytes(), manifest_path.read_bytes()
        _, expected = normalize_wide(raw, manifest, source_name=raw_path.name,
                                     manifest_name=manifest_path.name)
        if _canonical(claimed) != _canonical(expected):
            raise InputError("sidecar differs from reproducible wide import (hash, filename or cell mapping)")
        if expected["plate_size"] != report["plate_size"]:
            raise InputError("import and audit plate sizes differ")
        observed = report["inputs"]["observed"]
        if expected["normalized"]["sha256"] != observed["sha256"]:
            raise InputError("normalized CSV does not match the audited observed snapshot")
        links = {link["normalized_record_end_line"]: link for link in expected["links"]}
        lines = {row.line for row in tables["observed"]}
        if len(links) != len(expected["links"]) or set(links) != lines or len(links) != observed["rows"]:
            raise InputError("raw cell mapping does not cover observed records exactly once")
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise InputError(f"import provenance: {exc}") from exc

    # Copy findings instead of changing the v1 report returned by audit().
    issues = []
    for item in report["issues"]:
        evidence = [dict(entry, raw_cell=links[entry["line"]])
                    if entry["source"] == "observed" else dict(entry)
                    for entry in item["evidence"]]
        issues.append(dict(item, evidence=evidence))
    return dict(report, schema="plateaudit.report.v2", issues=issues,
                import_provenance=dict(expected, verification="reproduced",
                                       sidecar={"file": sidecar_path.name,
                                                "sha256": hashlib.sha256(sidecar_bytes).hexdigest()}))
