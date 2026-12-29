# PlateAudit

**A read-only, offline consistency check for plate-shaped experimental data.** Compare what was planned, what was recorded as executed, and what was actually observed before interpreting measurements. No model API, network, instrument access or external runtime packages.

A normal table join can silently attach a plausible reading to the wrong plate. PlateAudit joins by normalized identities, reports both sides of a mismatch, and includes input-row evidence and file SHA-256 hashes. It never fixes, remaps or modifies the source records.

## Quick start

Requires Python 3.10 or later. From the repository root, no installation needed:

```bash
python -m plateaudit --plan examples/clean/plan.csv --execution examples/clean/execution.csv --observed examples/clean/observed.csv
# PlateAudit: clean (0 findings)
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed examples/wrong-plate/observed.csv
# reports missing_read, unplanned_read, read_after_skipped and sample mismatches
```

For machine-readable results append `--format json`; use `--plate-size 384` for 384-well coordinates. Exit codes: **0** no findings; **1** reconciliation findings; **2** malformed input or invalid CLI arguments. A code 0 indicates consistency within this audit, **not** evidence that an assay succeeded, a device is calibrated, or a dataset is scientifically valid. Explicit skipped wells without reads can be consistent; failed wells always receive a finding.

Install from a checked-out copy with `python -m pip install .`, then use the `plateaudit` command. This version is not published on PyPI.

## Visual report

Generate a self-contained report (exit 1 is expected for this fixture):

```bash
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed examples/wrong-plate/observed.csv --format html > report.html
```

Open `report.html` in a browser. Each run/plate pair has a correctly-sized plate map with distinct **finding**, **no finding**, **skipped**, and **no data** states. Active wells link to a row-by-row table of planned, recorded and observed measurements, finding codes and evidence. The summary includes issue counts and SHA-256 input fingerprints. No JavaScript, external fonts, analytics or network assets are used; all record-derived text is escaped. The HTML includes the original sample and value fields, so keep it local or share only with an authorized audience. The existing text and JSON formats, schema v1, and exit codes are unchanged.

## Three input contracts

All files are CSV, UTF-8 (optionally BOM), with a header and one record per row. All examples are fictional.

| File | Required columns | Primary key |
| --- | --- | --- |
| Plan | run_id, plate_id, well, sample_id, channel, read_index | run_id + plate_id + well + channel + read_index |
| Execution | run_id, plate_id, well, sample_id, status | run_id + plate_id + well |
| Observed | run_id, plate_id, well, channel, read_index, value | run_id + plate_id + well + channel + read_index |

- Identifiers are case-sensitive and must be nonempty, trimmed, printable strings, except well labels and read indices. Well aliases normalize *after* coordinate validation: A1, a01, A01 are identical; read_index is a positive integer, so 1 and 01 also match.
- A single plate geometry applies to the audit: 96 (A–H, 1–12) or 384 (A–P, 1–24). Other geometries require a future adapter.
- Plan describes expected measurements; the same well may have multiple channels/indices but must have a consistent sample ID.
- Execution is one terminal receipt per well: success, skipped or failed. A missing receipt is not a skip. If retries exist, reconcile them upstream to one terminal record.
- Observed value is a finite decimal or blank, never imputed. Observed `sample_id` is optional; omission means it can't be independently checked. Extra columns are ignored. Unexpected row structure, malformed coordinates or invalid numbers produce input errors, not partial success.

The synthetic wrong-plate fixture has A01 on both P1 and P2, but an x-channel measurement is attributed to the wrong plate. The report identifies the expected measurement on P1 that never appeared and the unplanned observation on P2, despite the plausible numerical value.

## Reports

`plateaudit.report.v1` contains status, issue_count, plate_size, per-input file name/hash/record count, and a stable sorted issues array. Each finding has a code, normalized identity, description and evidence listing source role, original well label and the physical CSV line on which the record ends (usually the record's line; multiline quoted cells may end later). Inputs remain untouched. Duplicate normalized keys are reported rather than arbitrarily picking a matching row.

| Finding | Meaning |
| --- | --- |
| duplicate_plan / duplicate_execution / duplicate_observed | The same normalized identity occurs more than once. |
| inconsistent_plan_sample | Planned sample IDs disagree across channels/indices for the same well. |
| missing_receipt / unplanned_execution | Missing or unexpected terminal execution record. |
| execution_failed / execution_sample_mismatch | Failure or sample inconsistency reported in execution. |
| missing_read / unplanned_read | Expected successful measurement absent or observation not planned. |
| read_without_receipt / read_after_skipped / read_after_failed | Observation has no valid success receipt. |
| blank_read | No numeric value; not the same as zero. |
| observed_sample_mismatch / observed_execution_mismatch | Provided observed sample ID disagrees with plan or execution. |

The audit checks consistency against supplied data, not truthfulness of those data. It cannot detect a consistently mislabeled plate with no independent identifying evidence. It does not infer plate rotation, correct names, certify instruments, handle proprietary vendor exports, or evaluate clinical/biological validity. Reports contain identifiers and should be handled like input records. JSON is the recommended output for downstream automation; always inspect findings before decision-making.

## Development

```bash
python -m unittest discover -s tests -v
```

The suite covers normalized aliases, cross-plate/run isolation, multichannel/index observations, duplicate records, missing receipts, failed/skipped status, incorrect sample IDs, blanks versus zeros, malformed inputs, wrong-plate evidence the real CLI exit codes/read-only contract, HTML geometry and cross-plate isolation, evidence links, report determinism, and escaping untrusted input. Local verification was on Python 3.12; CI is configured for 3.10–3.13.

## Related projects

[PlatePlan](https://github.com/jensenlab/PlatePlan) and [PlateEditor](https://github.com/vindelorme/PlateEditor) address layout and plate data handling. [MTPHandler](https://github.com/FAIRChemistry/MTPHandler) and [Parsley](https://github.com/ec363/parsleyapp) address parsing and enrichment. PlateAudit focuses on the three-way consistency audit and can complement normalized data from such tools. No code or data from those projects is bundled.

This is an early independent project developed with AI assistance using only synthetic examples. No human validation of instrument/assay performance is claimed. MIT licensed.
