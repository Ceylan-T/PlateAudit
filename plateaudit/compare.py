"""Compare two explicitly supplied plate-data snapshots without guessing identities."""
from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal
from html import escape
import json
import sys

from .audit import InputError, SHAPES, audit_with_rows
from .provenance import attach_verified_provenance

ROLES = ("plan", "execution", "observed")
FIELDS = ("run_id", "plate_id", "well", "channel", "read_index")


def _index(rows, role):
    result = defaultdict(list)
    for row in rows:
        result[row.well_key if role == "execution" else row.measurement].append(row)
    return result


def _locator_map(report):
    return {link["normalized_record_end_line"]: link
            for link in report.get("import_provenance", {}).get("links", [])}


def _describe(row, raw_cells):
    evidence = row.evidence()
    if row.source == "observed" and row.line in raw_cells:
        evidence["raw_cell"] = raw_cells[row.line]
    return {
        "sample_id": row.sample, "status": row.status, "value": row.value,
        "evidence": evidence,
    }


def _issue_index(report):
    groups = defaultdict(list)
    for issue in report["issues"]:
        grouped = (
            tuple(issue["identity"].get(field) for field in FIELDS),
            issue["code"],
        )
        groups[grouped].append(issue)
    return groups


def compare_snapshots(before_report, before_tables, after_report, after_tables):
    """Compare validated, independently audited snapshots using exact normalized keys.

    Ignores row order and coordinate/index spelling. Decimal equality is exact;
    representation differences are distinct findings. Never pairs ambiguous rows.
    """
    if before_report["plate_size"] != after_report["plate_size"]:
        raise InputError("snapshot plate sizes differ")
    differences = []
    old_cells = _locator_map(before_report)
    new_cells = _locator_map(after_report)
    for role in ROLES:
        before = _index(before_tables[role], role)
        after = _index(after_tables[role], role)
        for key in sorted(before.keys() | after.keys()):
            previous, current = before.get(key, []), after.get(key, [])
            if len(previous) > 1 or len(current) > 1:
                changes = ["ambiguous_key"]
                if not previous:
                    changes.append("added")
                if not current:
                    changes.append("removed")
            elif not previous:
                changes = ["added"]
            elif not current:
                changes = ["removed"]
            else:
                a, b = previous[0], current[0]
                changes = []
                if a.sample != b.sample:
                    changes.append("sample_changed")
                if a.status != b.status:
                    changes.append("status_changed")
                if role == "observed":
                    # Blanks and zero are distinct; finite decimals were
                    # validated by read_table. Avoid subtraction/rounding.
                    av = Decimal(a.value) if a.value.strip() else None
                    bv = Decimal(b.value) if b.value.strip() else None
                    if av != bv:
                        changes.append("value_changed")
                    elif a.value != b.value:
                        changes.append("representation_changed")
            if changes:
                differences.append({
                    "role": role, "identity": dict(zip(FIELDS, key)),
                    "changes": changes,
                    "baseline": [_describe(row, old_cells) for row in previous],
                    "current": [_describe(row, new_cells) for row in current],
                })
    old_issues, new_issues = _issue_index(before_report), _issue_index(after_report)
    issue_deltas = []
    for key, code in sorted(old_issues.keys() | new_issues.keys(),
                            key=lambda item: tuple(str(v) for v in item[0]) + (item[1],)):
        a, b = old_issues.get((key, code), []), new_issues.get((key, code), [])
        if len(a) != len(b):
            issue_deltas.append({
                "identity": {f: v for f, v in zip(FIELDS, key) if v is not None},
                "code": code, "direction": "increased" if len(b) > len(a) else "decreased",
                "baseline_count": len(a), "current_count": len(b),
                "baseline_evidence": [r["evidence"] for r in a],
                "current_evidence": [r["evidence"] for r in b],
            })
    return {
        "schema": "plateaudit.snapshot-diff.v1",
        "plate_size": before_report["plate_size"],
        "status": "different" if differences or issue_deltas else "identical",
        "baseline": {"inputs": before_report["inputs"],
                     "issue_count": before_report["issue_count"],
                     "provenance_reproduced": "import_provenance" in before_report},
        "current": {"inputs": after_report["inputs"],
                    "issue_count": after_report["issue_count"],
                    "provenance_reproduced": "import_provenance" in after_report},
        "difference_count": len(differences), "differences": differences,
        "issue_deltas": issue_deltas,
    }


def render_html(report):
    """Offline report; every user-controlled value is escaped."""
    def display(value):
        return escape(json.dumps(value, ensure_ascii=True, indent=2))

    rows = []
    for item in report["differences"]:
        role = escape(item["role"])
        identity = display(item["identity"])
        changes = escape(", ".join(item["changes"]))
        before = display(item["baseline"])
        after = display(item["current"])
        rows.append(f'<tr data-role="{role}"><td>{role}</td><td><pre>{identity}</pre></td>'
                    f'<td>{changes}</td><td><pre>{before}</pre></td><td><pre>{after}</pre></td></tr>')
    if not rows:
        rows.append('<tr><td colspan="5">No record differences observed.</td></tr>')
    issues = []
    for item in report["issue_deltas"]:
        issues.append(f'<tr><td><pre>{display(item["identity"])}</pre></td>'
                      f'<td>{escape(item["code"])}</td><td>{escape(item["direction"])}</td>'
                      f'<td>{item["baseline_count"]} → {item["current_count"]}</td>'
                      f'<td><pre>{display(item["baseline_evidence"])}</pre></td>'
                      f'<td><pre>{display(item["current_evidence"])}</pre></td></tr>')
    if not issues:
        issues.append('<tr><td colspan="6">No finding count changes.</td></tr>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>PlateAudit · Snapshot comparison</title>
<style>
body{{background:#f5f7fb;color:#17243c;font:15px/1.5 system-ui,sans-serif;margin:2rem}}
h1{{margin-bottom:.2rem}}p{{max-width:75ch}}.summary{{padding:.8rem;background:#e4ecfa;border-radius:8px}}
.box{{overflow-x:auto}}table{{border-collapse:collapse;background:white;width:100%}}
td,th{{padding:.65rem;border:1px solid #dce3ef;text-align:left;vertical-align:top}}
th{{background:#192b49;color:white}}pre{{font:12px/1.4 monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:0}}
input,select{{font:inherit;padding:.4rem;margin-right:1rem}}details{{margin-block:1rem}}
</style>
<h1>Snapshot comparison</h1>
<p class="summary">{report["difference_count"]} record-key differences ·
{report["baseline"]["issue_count"]} baseline findings → {report["current"]["issue_count"]} current findings</p>
<p>Exact run, plate, well, channel and read-index keys (execution is per well).
No automatic mapping, correction or scientific interpretation. An unchanged
snapshot may contain existing audit findings. A decreased count is not proof of resolution.</p>
<h2>Record differences</h2>
<label>Role <select id="role"><option value="">All</option><option>plan</option>
<option>execution</option><option>observed</option></select></label>
<label>Search <input id="query" type="search" placeholder="Identifier or change"></label>
<strong id="shown"></strong>
<div class="box"><table><thead><tr><th>Role</th><th>Identity</th><th>Changes</th><th>Baseline</th><th>Current</th></tr></thead>
<tbody id="diffs">{"".join(rows)}</tbody></table></div>
<h2>Finding count changes</h2><div class="box"><table><thead><tr><th>Identity</th><th>Code</th><th>Direction</th><th>Count</th><th>Baseline evidence</th><th>Current evidence</th></tr></thead><tbody>{"".join(issues)}</tbody></table></div>
<details><summary>Baseline file fingerprints and provenance</summary><pre>{display(report["baseline"])}</pre></details>
<details><summary>Current file fingerprints and provenance</summary><pre>{display(report["current"])}</pre></details>
<p>Contains original identifiers, numeric text and source locators. Keep private.</p>
<script>
const role=document.getElementById('role'),query=document.getElementById('query');
function filter(){{let shown=0;for(const row of document.querySelectorAll('#diffs tr[data-role]')){{
row.hidden=!!((role.value&&row.dataset.role!==role.value)||!row.textContent.toLowerCase().includes(query.value.toLowerCase()));
if(!row.hidden)shown++;}}document.getElementById('shown').textContent=shown+' shown';}}
role.addEventListener('change',filter);query.addEventListener('input',filter);filter();
</script></html>"""


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, prog="plateaudit compare")
    for prefix in ("baseline-", ""):
        for role in ROLES:
            p.add_argument("--" + prefix + role, required=True)
        for provenance in ("provenance", "raw-source", "import-manifest"):
            p.add_argument("--" + prefix + provenance)
    p.add_argument("--plate-size", type=int, choices=SHAPES, default=96)
    p.add_argument("--format", choices=("json", "html"), default="json")
    args = p.parse_args(argv)

    def load(prefix):
        values = vars(args)
        report, tables = audit_with_rows(*(values[prefix + role] for role in ROLES),
                                         args.plate_size)
        provenance = tuple(values[prefix + option] for option in
                           ("provenance", "raw_source", "import_manifest"))
        if any(x is not None for x in provenance):
            if not all(x is not None for x in provenance):
                raise InputError("each side's provenance, raw-source and import-manifest must be supplied together")
            report = attach_verified_provenance(report, tables, *provenance)
        return report, tables

    try:
        report = compare_snapshots(*load("baseline_"), *load(""))
        print(render_html(report) if args.format == "html"
              else json.dumps(report, ensure_ascii=True, indent=2))
    except InputError as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    return 1 if report["status"] == "different" else 0
