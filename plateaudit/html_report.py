"""Self-contained HTML plate maps, generated without JavaScript or network assets."""
from collections import defaultdict
from html import escape

from .audit import SHAPES

CSS = """
:root{color-scheme:light;--ink:#172a3d;--muted:#51657b;--line:#dce4eb;--bg:#f4f7fa;--white:#fff;
--alert:#972b22;--alert-bg:#fde8e6;--ok:#176042;--ok-bg:#dcf3e8;--skip:#795407;--skip-bg:#fff1ca}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,sans-serif;line-height:1.5}
main{max-width:1280px;margin:auto;padding:32px 24px 72px}header{padding:6px 0 16px}
.eyebrow{font-size:.78rem;letter-spacing:.12em;text-transform:uppercase;font-weight:700;color:var(--muted)}
h1{font-size:2.2rem;line-height:1.16;margin:10px 0}h2{font-size:1.4rem;margin:0 0 4px}h3{margin:20px 0 8px}
p{margin:8px 0}.soft{color:var(--muted)}a{color:#125a98}a:focus-visible,summary:focus-visible{outline:3px solid #125a98;outline-offset:3px}
.summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px;margin:24px 0}
.stat,.panel{background:var(--white);border:1px solid var(--line);border-radius:12px;padding:16px 20px}
.stat b{display:block;font-size:1.8rem;margin-top:2px}.stat span{font-size:.86rem;color:var(--muted)}
.legend{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0 24px}.badge{padding:5px 10px;border:1px solid var(--line);border-radius:8px;font-size:.88rem;font-weight:650}
.finding{background:var(--alert-bg);color:var(--alert)}.clear{background:var(--ok-bg);color:var(--ok)}
.skipped{background:var(--skip-bg);color:var(--skip)}.unused{background:#eef2f6;color:#6b7b8c}
nav{margin:12px 0 26px;display:flex;gap:8px;flex-wrap:wrap}nav a{background:var(--white);border:1px solid var(--line);padding:6px 10px;border-radius:6px;text-decoration:none;overflow-wrap:anywhere}
.panel{margin:24px 0}.scroll{overflow-x:auto;padding:4px 1px 12px}.plate{border-spacing:4px;table-layout:auto;margin:auto}
.plate caption{text-align:left;color:var(--muted);font-size:.85rem;padding:4px 0 8px}.plate th{font-size:.82rem;color:var(--muted);font-weight:600;text-align:center;min-width:25px}
.plate td{text-align:center;min-width:43px;padding:0;height:42px}.plate .well{display:flex;flex-direction:column;align-items:center;justify-content:center;border:1px solid var(--line);border-radius:7px;min-height:42px;text-decoration:none;font-size:.75rem;line-height:1.15;font-weight:650}
.plate .well small{font-size:.67rem;font-weight:400}.plate .well.unused{border-style:dashed}.plate .well.finding{border-color:#ca938c}
.plate .well.clear{border-color:#8dc8ad}.plate .well.skipped{border-color:#dcc582}
.details{width:100%;border-collapse:collapse;font-size:.9rem}.details th{background:#eff4f8;text-align:left;padding:10px;white-space:nowrap}
.details td{border-top:1px solid var(--line);padding:10px;vertical-align:top;overflow-wrap:anywhere;min-width:90px}
.details ul{padding-left:18px;margin:0}.details li{margin-bottom:6px}.details li:last-child{margin-bottom:0}.details tr:target{outline:3px solid #125a98;outline-offset:-3px;background:#edf5ff}
.evidence{color:var(--muted);font-size:.8rem;display:block;line-height:1.4}code{font-family:ui-monospace,monospace;overflow-wrap:anywhere;font-size:.84em}
.source{font-size:.9rem;overflow-wrap:anywhere}.source li{margin:7px 0}.warning{border-left:4px solid #9db2c5;padding:8px 12px;background:#ecf2f7;border-radius:2px}
footer{margin-top:25px;color:var(--muted);font-size:.83rem} @media(max-width:650px){main{padding:20px 12px}h1{font-size:1.8rem}.panel{padding:14px 12px}}
@media print{body{background:#fff}main{padding:0}.panel{break-inside:avoid}.plate .well{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
"""


def _e(value):
    return escape(str(value), quote=True)


def _status(rows, findings):
    if findings:
        return "finding", f"{len(findings)} issue" + ("s" if len(findings) != 1 else "")
    if not rows:
        return "unused", "No data"
    if any(r.source == "execution" and r.status == "skipped" for r in rows):
        return "skipped", "Skipped"
    return "clear", "No finding"


def _raw_label(cell):
    return (f"Raw cell: record end line {cell['raw_record_end_line']}, "
            f"column {cell['raw_column_index']} ({cell['raw_column']}) · well {cell['raw_well']}")


def _entries(rows, raw_cells=None):
    if not rows:
        return '<span class="soft">—</span>'
    result = []
    for row in rows:
        label = f"{row.source}:{row.line} · {row.original_well}"
        sample = f"sample {row.sample}" if row.sample is not None else "sample not supplied"
        extra = f" · {row.measurement[3]} / read {row.measurement[4]}" if row.measurement is not None else ""
        if row.status is not None:
            extra += f" · {row.status}"
        if row.value is not None:
            extra += f" · {'blank' if not row.value.strip() else row.value}"
        raw = (raw_cells or {}).get(row.line) if row.source == "observed" else None
        origin = f"<span class='evidence'>{_e(_raw_label(raw))}</span>" if raw else ""
        result.append(f"<li>{_e(sample + extra)}<span class='evidence'>{_e(label)}</span>{origin}</li>")
    return "<ul>" + "".join(result) + "</ul>"


def _findings(issues):
    if not issues:
        return '<span class="soft">No reconciliation findings</span>'
    content = []
    for issue in issues:
        identity = issue["identity"]
        measurement = (f" · {identity['channel']} / read {identity['read_index']}"
                       if "channel" in identity else "")
        evidence = ", ".join(f"{e['source']}:{e['line']} ({e['original_well']})"
                             for e in issue["evidence"])
        raw = "".join(f"<span class='evidence'>{_e(_raw_label(e['raw_cell']))}</span>"
                      for e in issue["evidence"] if "raw_cell" in e)
        content.append(f"<li><strong>{_e(issue['code'])}</strong>{_e(measurement)}"
                       f"<br>{_e(issue['message'])}<span class='evidence'>{_e(evidence)}</span>{raw}</li>")
    return "<ul>" + "".join(content) + "</ul>"


def render_html(report, tables):
    """Render a report from the same audited input snapshot, escaping every data value."""
    imported = report.get("import_provenance")
    raw_cells = ({link["normalized_record_end_line"]: link for link in imported["links"]}
                 if imported else None)
    plate_size = report["plate_size"]
    nr, nc = SHAPES[plate_size]
    wells = defaultdict(list)
    for rows in tables.values():
        for row in rows:
            wells[row.well_key].append(row)
    findings = defaultdict(list)
    for issue in report["issues"]:
        ident = issue["identity"]
        findings[(ident["run_id"], ident["plate_id"], ident["well"])].append(issue)

    plates = sorted({key[:2] for key in wells} | {key[:2] for key in findings})
    impacted = sum(bool(items) for items in findings.values())
    skipped = sum(_status(rows, findings.get(key, []))[0] == "skipped" for key, rows in wells.items())
    intro = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        "<title>PlateAudit | Reconciliation report</title><style>" + CSS + "</style></head><body><main>"
        "<header><div class='eyebrow'>PlateAudit · offline report</div>"
        "<h1>Plate reconciliation</h1><p class='soft'>Planned → recorded execution → observed measurement</p>"
        "<p class='warning'>Consistency check only. No finding does not establish scientific validity. "
        "Blank values are not zero; empty wells have no supplied records.</p></header>"
        "<section class='summary' aria-label='Report summary'>"
    )
    metrics = [
        ("Run / plate pairs", len(plates)), ("Wells with records", len(wells)),
        ("Wells with findings", impacted), ("Findings", report["issue_count"]),
        ("Skipped without findings", skipped),
    ]
    parts = [intro]
    for label, value in metrics:
        parts.append(f"<div class='stat'><span>{_e(label)}</span><b>{value}</b></div>")
    parts.append("</section><div class='legend' aria-label='Legend'>"
                 "<span class='badge finding'>! Finding</span><span class='badge clear'>✓ No finding</span>"
                 "<span class='badge skipped'>— Skipped</span><span class='badge unused'>· No data</span></div>"
                 "<nav aria-label='Jump to plate'>")
    for pi, (run, plate) in enumerate(plates, 1):
        parts.append(f"<a href='#plate-{pi}'>{_e(run)} / {_e(plate)}</a>")
    parts.append("</nav>")
    for pi, (run, plate) in enumerate(plates, 1):
        label = f"{run} / {plate}"
        # Coordinates and numerical IDs derive only from fixed geometry.
        all_coords = [f"{chr(65+r)}{c:02d}" for r in range(nr) for c in range(1, nc+1)]
        active = [well for well in all_coords if (run, plate, well) in wells or (run, plate, well) in findings]
        count = sum(len(findings.get((run, plate, well), [])) for well in active)
        parts.append(f"<section id='plate-{pi}' class='panel'><h2>{_e(label)}</h2>"
                     f"<p class='soft'>{plate_size}-well plate · {len(active)} wells with records or findings · {count} findings</p>"
                     "<div class='scroll'><table class='plate'><caption>Click a recorded well to jump to its evidence.</caption>"
                     "<thead><tr><th scope='col'>Row</th>")
        parts.extend(f"<th scope='col'>{c}</th>" for c in range(1, nc+1))
        parts.append("</tr></thead><tbody>")
        for r in range(nr):
            row_label = chr(65 + r)
            parts.append(f"<tr><th scope='row'>{row_label}</th>")
            for c in range(1, nc+1):
                well = f"{row_label}{c:02d}"
                key = (run, plate, well)
                state, text = _status(wells.get(key, []), findings.get(key, []))
                symbol = {"finding": "!" + str(len(findings.get(key, []))), "clear": "✓",
                          "skipped": "—", "unused": "·"}[state]
                cell = f"<span>{well}</span><small>{symbol}</small>"
                title = _e(f"{label} / {well}: {text}")
                if state == "unused":
                    entry = f"<span class='well {state}' title='{title}' aria-label='{title}'>{cell}</span>"
                else:
                    entry = f"<a class='well {state}' href='#well-{pi}-{well}' title='{title}' aria-label='{title}'>{cell}</a>"
                parts.append("<td>" + entry + "</td>")
            parts.append("</tr>")
        parts.append("</tbody></table></div><h3>Well evidence</h3><div class='scroll'>"
                     "<table class='details'><thead><tr><th scope='col'>Well</th><th scope='col'>Plan</th>"
                     "<th scope='col'>Execution</th><th scope='col'>Observed</th><th scope='col'>Findings</th>"
                     "</tr></thead><tbody>")
        for well in active:
            key = (run, plate, well)
            rows = wells.get(key, [])
            items = findings.get(key, [])
            state, text = _status(rows, items)
            parts.append(f"<tr id='well-{pi}-{well}'><th scope='row'>{well}<br><span class='badge {state}'>{_e(text)}</span></th>")
            for source in ("plan", "execution", "observed"):
                parts.append("<td>" + _entries([row for row in rows if row.source == source], raw_cells) + "</td>")
            parts.append("<td>" + _findings(items) + "</td></tr>")
        parts.append("</tbody></table></div></section>")
    parts.append("<section class='panel'><h2>Input provenance</h2><p class='soft'>SHA-256 hashes identify the exact input bytes.</p><ul class='source'>")
    for role, meta in report["inputs"].items():
        parts.append(f"<li><strong>{_e(role)}</strong>: {_e(meta['file'])} · {meta['rows']} records<br>"
                     f"<code>{_e(meta['sha256'])}</code></li>")
    if imported:
        parts.append("</ul><h3>Reproduced wide import</h3><p class='soft'>The supplied source, manifest "
                     "and cell map reproduce the exact audited CSV; this does not establish their truthfulness.</p>"
                     "<ul class='source'>")
        for key in ("source", "manifest", "sidecar"):
            meta = imported[key]
            parts.append(f"<li><strong>{_e(key)}</strong>: {_e(meta['file'])}<br>"
                         f"<code>{_e(meta['sha256'])}</code></li>")
    parts.append("</ul></section><footer>Generated locally by PlateAudit. Reports contain identifiers; "
                 "store and share them with the same care as the underlying input files.</footer></main></body></html>")
    return "".join(parts)
