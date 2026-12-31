"""Read-only QA dashboard across an explicitly ordered archive of CSV snapshots."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from html import escape
import json
from pathlib import Path
import sys

from .audit import InputError, SHAPES, read_table, reconcile

ROLES = ("plan", "execution", "observed")
MAX_TRIPLES = 64
MAX_BYTES = 64 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_REPORT_BYTES = 64 * 1024 * 1024


def _index(rows, role):
    result = defaultdict(list)
    for row in rows:
        result[row.well_key if role == "execution" else row.measurement].append(row)
    return result


def _coverage(tables):
    indexes = {role: _index(tables[role], role) for role in ROLES}
    counts = {}
    for role, index in indexes.items():
        counts[role] = {
            "records": len(tables[role]),
            "unique_identity_count": sum(len(rows) == 1 for rows in index.values()),
            "ambiguous_identity_count": sum(len(rows) > 1 for rows in index.values()),
            "records_in_ambiguous_identities": sum(len(rows) for rows in index.values()
                                                   if len(rows) > 1),
        }
    plan, execution, observed = (indexes[role] for role in ROLES)
    categories = dict.fromkeys((
        "ambiguous_plan", "missing_receipt", "ambiguous_receipt",
        "skipped_receipt", "failed_receipt", "success_receipt",
    ), 0)
    success = dict.fromkeys(("missing", "ambiguous", "blank", "nonblank"), 0)
    for key, plans in plan.items():
        receipts = execution.get(key[:3], [])
        reads = observed.get(key, [])
        if len(plans) > 1:
            categories["ambiguous_plan"] += 1
        elif not receipts:
            categories["missing_receipt"] += 1
        elif len(receipts) > 1:
            categories["ambiguous_receipt"] += 1
        else:
            status = receipts[0].status
            categories[status + "_receipt"] += 1
            if status == "success":
                category = ("missing" if not reads else "ambiguous" if len(reads) > 1
                            else "blank" if not reads[0].value.strip() else "nonblank")
                success[category] += 1
    return {
        "roles": counts,
        "planned_measurement_identities": len(plan),
        "planned_measurements_by_receipt": categories,
        "unique_plan_and_success_receipt_observation": success,
    }


def batch_audit(triples, plate_size=96):
    """Audit each independently supplied triple once; duplicate SHA triples skipped.

    Each input file is read once with a bounded read; same bytes are used for
    hashing and validation. No inferred identity or chronology.
    """
    total_bytes, total_records = 0, 0
    seen, snapshots, skipped = {}, [], []
    overlap = defaultdict(list)
    if plate_size not in SHAPES:
        raise InputError("unsupported plate size")
    for position, triple in enumerate(triples, 1):
        if position > MAX_TRIPLES:
            raise InputError("batch supports at most 64 supplied triples")
        if len(triple) != 3:
            raise InputError("every triple requires plan, execution and observed")
        inputs, tables = {}, {}
        for role, path in zip(ROLES, triple):
            path = Path(path)
            try:
                with path.open("rb") as stream:
                    raw = stream.read(MAX_BYTES - total_bytes + 1)
            except OSError as exc:
                raise InputError(f"{role}: {exc}") from exc
            total_bytes += len(raw)
            if total_bytes > MAX_BYTES:
                raise InputError("batch inputs exceed 64 MiB")
            table, meta = read_table(path, role, plate_size, raw=raw)
            total_records += len(table)
            if total_records > MAX_RECORDS:
                raise InputError("batch inputs exceed 100,000 records")
            tables[role], inputs[role] = table, meta
        identity = tuple(inputs[role]["sha256"] for role in ROLES)
        if identity in seen:
            skipped.append({"supplied_position": position,
                            "original_position": seen[identity], "inputs": inputs})
            continue
        # The exact same validation and issue generator as a single audit.
        if not tables["plan"]:
            raise InputError("plan must contain at least one expected measurement")
        seen[identity] = position
        issues = reconcile(*(tables[role] for role in ROLES))
        counts = dict(sorted(Counter(issue["code"] for issue in issues).items()))
        grouped = defaultdict(lambda: {role: [] for role in ROLES})
        for role, rows in tables.items():
            for row in rows:
                grouped[row.well_key[:2]][role].append(row)
        per_plate = []
        for key, subgroup in sorted(grouped.items()):
            overlap[key].append(position)
            per_plate.append({
                "run_id": key[0], "plate_id": key[1], "coverage": _coverage(subgroup),
            })
        snapshots.append({
            "position": position, "inputs": inputs, "issue_count": len(issues),
            "issues": issues, "issue_counts_by_code": counts,
            "coverage": _coverage(tables), "plates": per_plate,
        })
    if not snapshots:
        raise InputError("batch requires at least one triple")
    totals = Counter()
    for snapshot in snapshots:
        totals.update(snapshot["issue_counts_by_code"])
    return {
        "schema": "plateaudit.archive-report.v1",
        "plate_size": plate_size,
        "status": "findings" if totals else "clean",
        "snapshots": snapshots, "skipped_repeated_imports": skipped,
        "overlapping_run_plates": [
            {"run_id": k[0], "plate_id": k[1], "snapshot_positions": positions}
            for k, positions in sorted(overlap.items()) if len(positions) > 1
        ],
        "total_finding_instances": sum(totals.values()),
        "issue_counts_by_code": dict(sorted(totals.items())),
    }


def render_html(report):
    """Standalone heatmap and source drill-down, with all data escaped."""
    def display(value):
        return escape(json.dumps(value, ensure_ascii=True, indent=2))

    snapshots = report["snapshots"]
    header = "".join(f'<th>#{s["position"]}</th>' for s in snapshots)
    rows = []
    for code, total in report["issue_counts_by_code"].items():
        cells = []
        for snapshot in snapshots:
            position = snapshot["position"]
            count = snapshot["issue_counts_by_code"].get(code, 0)
            if count:
                cells.append(f'<td class="finding"><button class="heat" data-position="{position}" '
                             f'data-code="{escape(code, quote=True)}">{count}</button></td>')
            else:
                cells.append('<td class="none">0</td>')
        rows.append(f'<tr><th>{escape(code)}</th>{"".join(cells)}<td>{total}</td></tr>')
    if not rows:
        rows.append(f'<tr><td colspan="{len(snapshots)+2}">No findings in supplied snapshots.</td></tr>')
    evidence = []
    coverages = []
    for snap in snapshots:
        position = snap["position"]
        for issue in snap["issues"]:
            code = escape(issue["code"], quote=True)
            evidence.append(
                f'<tr data-position="{position}" data-code="{code}"><td>#{position}</td>'
                f'<td>{code}</td><td><pre>{display(issue["identity"])}</pre></td>'
                f'<td>{escape(issue["message"])}</td><td><pre>{display(issue["evidence"])}</pre></td></tr>')
        all_c = snap["coverage"]
        coverages.append(f'<details><summary>Snapshot #{position} · {snap["issue_count"]} findings</summary>'
                         f'<h3>Structural coverage</h3><pre>{display(all_c)}</pre>'
                         f'<h3>Per run/plate</h3><pre>{display(snap["plates"])}</pre>'
                         f'<h3>Input fingerprints and row counts</h3><pre>{display(snap["inputs"])}</pre></details>')
    all_codes = "".join(f'<option>{escape(code)}</option>' for code in report["issue_counts_by_code"])
    positions = "".join(f'<option value="{s["position"]}">#{s["position"]}</option>' for s in snapshots)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>PlateAudit · Archive quality</title>
<style>
body{{background:#f5f7fb;color:#1a2942;font:15px/1.5 system-ui,sans-serif;margin:2rem}}
h1{{margin-bottom:.3rem}}p{{max-width:80ch}}.table{{overflow-x:auto}}table{{border-collapse:collapse;background:white}}
td,th{{padding:.6rem;border:1px solid #dce3ef;vertical-align:top;text-align:left}}thead th{{background:#192b49;color:white}}
.finding{{background:#ffebe0}}.none{{background:#e1f3e9}}button{{font:inherit;padding:.15rem .5rem;cursor:pointer}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.4 monospace;margin:0}}details{{margin:.9em 0}}select,input{{font:inherit;margin-right:.8em}}
</style>
<h1>Archive quality dashboard</h1>
<p>{len(snapshots)} unique snapshots · {len(report["skipped_repeated_imports"])} repeated imports skipped ·
{report["total_finding_instances"]} finding instances. Snapshot positions reflect supplied order, not time or independent runs.
Totals are counts across snapshots, not pooled rates. Revisions can contain the same run/plate.</p>
<h2>Findings heatmap</h2>
<p>Click a positive number to filter the findings below. Zero means no such finding in that audit, not necessarily complete coverage.</p>
<div class="table"><table><thead><tr><th>Code</th>{header}<th>Instances</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<h2>Evidence</h2>
<label>Snapshot <select id="position"><option value="">All</option>{positions}</select></label>
<label>Code <select id="code"><option value="">All</option>{all_codes}</select></label>
<label>Search <input type="search" id="query"></label><strong id="shown"></strong>
<div class="table"><table><thead><tr><th>Snapshot</th><th>Finding</th><th>Identity</th><th>Message</th><th>Source evidence</th></tr></thead>
<tbody id="evidence">{"".join(evidence)}</tbody></table></div>
<h2>Coverage and fingerprints</h2>
<p>Observation categories are meaningful only for unique planned measurement keys with a unique success receipt.
A nonblank field is not proof of correctness. Blanks differ from absent records; ambiguous duplicates are not selected.</p>
{"".join(coverages)}
<details><summary>Overlapping run/plate identities</summary><pre>{display(report["overlapping_run_plates"])}</pre></details>
<details><summary>Repeated imports skipped</summary><pre>{display(report["skipped_repeated_imports"])}</pre></details>
<p>Contains original identifiers and evidence; keep local. This does not establish data validity or source authenticity.</p>
<script>
const pos=document.getElementById('position'),code=document.getElementById('code'),q=document.getElementById('query');
function filter(){{let count=0;for(const row of document.querySelectorAll('#evidence tr')){{
row.hidden=!!((pos.value&&row.dataset.position!==pos.value)||(code.value&&row.dataset.code!==code.value)||!row.textContent.toLowerCase().includes(q.value.toLowerCase()));
if(!row.hidden)count++;}}document.getElementById('shown').textContent=count+' shown';}}
pos.addEventListener('change',filter);code.addEventListener('change',filter);q.addEventListener('input',filter);
for(const button of document.querySelectorAll('.heat'))button.addEventListener('click',()=>{{pos.value=button.dataset.position;code.value=button.dataset.code;q.value='';filter();}});
filter();
</script></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, prog="plateaudit batch")
    parser.add_argument("--triple", nargs=3, metavar=("PLAN", "EXECUTION", "OBSERVED"),
                        required=True, action="append", type=Path)
    parser.add_argument("--plate-size", type=int, choices=SHAPES, default=96)
    parser.add_argument("--format", choices=("json", "html"), default="json")
    args = parser.parse_args(argv)
    try:
        report = batch_audit(args.triple, args.plate_size)
        output = (render_html(report) if args.format == "html"
                  else json.dumps(report, ensure_ascii=True, indent=2))
        if len(output.encode("utf-8")) > MAX_REPORT_BYTES:
            raise InputError("batch report exceeds 64 MiB")
        print(output)
    except (InputError, OSError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    return 1 if report["status"] == "findings" else 0
