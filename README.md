# PlateAudit

**English** | [简体中文](README.zh-CN.md)

**A read-only, offline consistency check for plate-shaped experimental data.** Compare what was planned, what was recorded as executed, and what was actually observed before interpreting measurements. No model API, network, instrument access or external runtime packages.

A normal table join can silently attach a plausible reading to the wrong plate. PlateAudit joins by normalized identities, reports both sides of a mismatch, and includes input-row evidence and file SHA-256 hashes. It never fixes, remaps or modifies the source records.

## Archive quality dashboard

Audit multiple independently retained normalized CSV triples. Repeated exact bytes are skipped; differing snapshots that contain the same run/plate are explicitly identified.

```bash
python -m plateaudit batch \
  --triple examples/clean/plan.csv examples/clean/execution.csv examples/clean/observed.csv \
  --triple examples/wrong-plate/plan.csv examples/wrong-plate/execution.csv examples/wrong-plate/observed.csv \
  --format html > archive.html
```

Open `archive.html` locally (exit 1 expected for this synthetic example). The dashboard shows an issue-code × snapshot heatmap. Click any positive count to filter the source evidence; use snapshot, code and text filters together. Expand each snapshot for coverage, per-run/plate counts and original file fingerprints. Without the HTML option, JSON (`plateaudit.archive-report.v1`) is printed.

- The order is the supplied triple order, not chronology. Identical SHA-256 triples are counted only once, even with different filenames; subsequent positions of distinct triples retain their original supplied index. Different triples with overlapping run/plate identities are flagged as overlapping snapshots, not counted as independent runs. Finding totals are snapshot counts, never empirical rates.
- Role coverage separates records with unique normalized identities and duplicate-key ambiguity.
- For every planned measurement identity, classify duplicate plans first; otherwise report missing, ambiguous, success, skipped or failed terminal receipt. Among unique planned keys with a unique success receipt only, distinguish missing observation, duplicate observation, blank value and nonblank value. A nonblank field does not certify correctness. No data are inferred, filled or corrected.
- Each snapshot uses the full original audit and retains original findings and source line evidence. Zero for an issue code means no such finding in that snapshot, not guaranteed coverage. This archive mode consumes normalized CSV only; verify wide-import provenance with the existing individual audit command first.
- One plate geometry per batch (default 96; use `--plate-size 384` where applicable). Limits: 64 supplied triples, 64 MiB input bytes, 100,000 input records, 64 MiB maximum output. Repeated imports count toward the input limits.

Exit **0**: all supplied audited snapshots clean, **1**: findings, **2**: invalid input. Duplicate imports and overlap metadata are informational. Reports include original identifiers, file names, hashes and line evidence; keep local or share only with authorized recipients.

## Archive byte-integrity verification

A clean reconciliation report is not a guarantee that an archived CSV remains
unchanged. Create a manifest of explicit file triples, preserve that manifest
separately, and verify the listed bytes later without modifying them. This is a
local integrity check, not a signature or certificate. SHA-256 fingerprints
follow the [Secure Hash Standard](https://csrc.nist.gov/pubs/fips/180-4/upd1/final).

Run the following POSIX-shell demo from the repository root. It copies the
existing synthetic fixture into a freshly generated temporary directory and
appends a single newline **only to the throwaway copy**, leaving the fixtures
untouched. Use each command individually if your shell stops on nonzero exit.

```bash
demo="$(mktemp -d)"
demo="$(cd "$demo" && pwd -P)"
mkdir "$demo/archive"
cp examples/clean/plan.csv examples/clean/execution.csv examples/clean/observed.csv "$demo/archive/"
python -m plateaudit archive seal --root "$demo/archive" \
  --triple plan.csv execution.csv observed.csv > "$demo/manifest.json"
python -m plateaudit archive verify --root "$demo/archive" \
  --manifest "$demo/manifest.json" --format html > "$demo/verified.html"
printf '\n' >> "$demo/archive/observed.csv"
python -m plateaudit archive verify --root "$demo/archive" \
  --manifest "$demo/manifest.json" --format html > "$demo/changed.html"
printf 'Demo files: %s\n' "$demo"
```

Open `verified.html` and `changed.html` in the printed demo directory.
The initial verification exits **0**. After the byte change, the second exits
**1** and identifies the copied observed CSV as mismatched. The demonstration
changes only the archive copy, not the source data or the saved manifest.
Even a change that does not alter interpreted values changes the byte digest.

- Seal accepts one or more explicit `--triple RELATIVE_PLAN RELATIVE_EXECUTION
  RELATIVE_OBSERVED` groups under one `--root`, and uses the existing common
  plate geometry (`--plate-size 96` or `384`). Each path is a relative POSIX
  path inside the root, not an inferred filename. The manifest is
  `plateaudit.archive-manifest.v1`. Preserve it with independent access controls;
  do not treat any user-editable manifest as a trusted timestamp or signature.
- Verification reads the specified manifest and root, without searching for or
  correcting files. It compares the **listed** role/path bytes and reports
  matching, missing or changed evidence. The JSON form
  (`plateaudit.archive-verification.v1`, default) or standalone HTML output is
  read-only; extra unlisted files are outside the scope. Verification does
  not re-run reconciliation or verify wide-import provenance.
- Seal exit **0** means the manifest was produced, even if its recorded audit
  contains findings. Verify exit **0** means all listed bytes match; **1**
  means missing or mismatched evidence; **2** means invalid/unsafe/unreadable
  input or invalid options. None of these establishes that files are authentic,
  measurements are valid, or the physical process succeeded.
- Secure reader limits: POSIX descriptor-relative open and no-follow support
  required (tested on Linux; Windows unsupported; not yet tested on macOS).
  Symlink ancestors or leaves, hardlinks, inode aliases, special files, unsafe
  relative paths and detectable concurrent changes are rejected. Use a real
  absolute root path (on macOS `/tmp` and `/var` can be symlinks). Up to 4,096
  relative paths, each at most 4,096 characters, 64 MiB aggregate file bytes,
  and 1 MiB manifest input. This is not an atomic directory snapshot.
- Do not verify an archive being actively modified. Only use authorized
  local directories and trusted manifests. Exported manifests/reports can
  include private file paths, identifiers or fingerprints. Keep them private.
  Shell redirection replaces files; the fresh demo directory avoids accidental
  replacement.

## Snapshot comparison

Compare two independently retained triples of plan, execution and observed CSV files. No files are modified:

```bash
python -m plateaudit compare \
  --baseline-plan examples/clean/plan.csv \
  --baseline-execution examples/clean/execution.csv \
  --baseline-observed examples/clean/observed.csv \
  --plan examples/wrong-plate/plan.csv \
  --execution examples/wrong-plate/execution.csv \
  --observed examples/wrong-plate/observed.csv \
  --format html > snapshot.html
```

Open `snapshot.html` locally; the synthetic example intentionally exits 1. Use the role selector and text filter to inspect changes. Without `--format html`, a JSON report (`plateaudit.snapshot-diff.v1`) prints to stdout. Select `--plate-size 384` for both snapshots if needed. Both runs use the existing input validation and complete audit.

- Exact normalized keys across snapshots: run, plate, well, channel, read index (execution is per well). Different run/plate identities do not match. Coordinate aliases and row ordering are ignored; no inferred identity or automatic remapping.
- Each changed key reports all applicable changes and both sides' rows, with source record-end lines. Added/removed records and ambiguous duplicate keys are distinct. Duplicates are never paired, even if repeated unchanged.
- Sample metadata and execution status are separate from observed numeric changes. Compare finite decimals exactly, without binary floats or rounding; e.g., 1.0 and 1.00 are equal numerically but different representations. Blank differs from zero.
- Findings are compared by code and normalized identity, with counts and source evidence on each side. A decreased count is not evidence of resolution (the record may be absent). Both snapshots' file hashes and original finding counts remain visible.
- Optional wide-import verification on each side: give `--baseline-provenance`, `--baseline-raw-source` and `--baseline-import-manifest` together for the baseline; give `--provenance`, `--raw-source` and `--import-manifest` together for the current snapshot. Verified changed observed rows include the reproduced raw cell locators.

Exit **0**: no detected changes or ambiguous keys (not necessarily a clean audit); **1**: detected differences, ambiguous keys or finding-count changes; **2**: malformed input, provenance verification failure or invalid arguments. Reports include original identifiers, values and evidence: keep them local. This is a data-consistency tool, not an interpretation or correction engine.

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

## Wide CSV import with raw-cell provenance

If the source is a wide table (one record per well, multiple explicitly mapped measurement columns), normalize it **before** auditing. The importer never reads the plan or execution records: an observation's run and plate must come from the export itself or from an independently obtained manifest value. Do not copy those identities from the experimental plan to make files join.

```bash
python -m plateaudit normalize-wide --input examples/wide/source.csv --manifest examples/wide/manifest.json --out-dir imported
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed imported/observed.csv --format html > report.html
# Exit 1 is expected: the source really says P2, not the planned P1.
```

The new output directory will contain `observed.csv` (compatible with the existing audit) and `provenance.json`. The importer validates the entire input before creating the directory and never overwrites an existing output path. Input files are untouched; imperfect provenance or a filesystem write failure returns 2 rather than success. For a write failure, use a new output path after checking any partial files.

### Manifest contract (`plateaudit.wide-import.v1`)

- `plate_size`: 96 or 384, `well_column`: exact source header.
- `identity`: both `run_id` and `plate_id` each specify `{"column": "header"}`, `{"value": "independent identifier"}`, or both (must agree in every record). A missing or conflicting identity is rejected; no inferred identity, guessed label, or plan-fill fallback.
- `measurements`: explicit list of `{"column": "header", "channel": "x", "read_index": 1}`. Every column and channel/read-index pair must be unique. All measurements, including zeros and blanks, are preserved, in raw column order.
- Optional `sample_column`: independent observed sample identity; if absent or blank, the normalized sample remains blank.
- Optional `ignore_columns`: exact list of headers not to import. Every source column must be assigned exactly once, so unmapped measurements cannot be dropped silently.

Provenance sidecar schema `plateaudit.import-provenance.v1` identifies the exact raw source, manifest and normalized bytes by SHA-256. Each normalized record-end line links to a source data-record number (1-based, excluding the header), physical source record-end line, original well, raw column name and 1-based column index, and whether each run/plate identity came from the export or an independent manifest value. A source record spanning multiple physical lines is located at its end line rather than the logical record number. The default v1 audit does not load the sidecar. Use the opt-in verification below before relying on raw cell locations.

### Verify evidence back to the raw export

After importing the example above, reproduce the import from all three original files instead of trusting a sidecar's claimed hashes or locators:

```bash
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed imported/observed.csv --format html --provenance imported/provenance.json --raw-source examples/wide/source.csv --import-manifest examples/wide/manifest.json > verified.html
```

Supply all three provenance options together. PlateAudit re-runs the importer on the exact supplied source and manifest bytes, compares every sidecar field and cell mapping, checks the audited CSV digest against the reproduced output, and verifies one-to-one coverage of every observed record. The file basenames of the source and manifest must match those recorded at import. A mismatch, stale/tampered sidecar, changed source/manifest or mismatched plate size is an input error (exit 2, no report). No files are rewritten.

When verified, HTML displays raw record-end line and column for observations and findings; text includes the locator for finding evidence. Use `--format json` with the same options to get `plateaudit.report.v2`, which includes verified import metadata and adds `raw_cell` to each observation evidence item. The default, without these options, remains JSON v1 and the original text/HTML. Verification checks reproducibility, **not** source authenticity, manifest truthfulness or scientific validity.

This generic adapter is intentionally explicit, not a proprietary instrument-format parser. It cannot establish that a source or manifest is truthful; independent identity and careful provenance remain necessary.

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

The suite covers normalized aliases, cross-plate/run isolation, multichannel/index observations, duplicate records, missing receipts, failed/skipped status, incorrect sample IDs, blanks versus zeros, malformed inputs, wrong-plate evidence, the real CLI exit codes/read-only contract, HTML geometry and cross-plate isolation, evidence links, report determinism, escaping untrusted input, independent wide-import identity, exact raw-cell locators, manifest conflicts, no-overwrite output behavior, reproducible source-to-finding links and rejection of tampered/stale provenance. Local verification was on Python 3.12; CI is configured for 3.10–3.13.

## Related projects

[PlatePlan](https://github.com/jensenlab/PlatePlan) and [PlateEditor](https://github.com/vindelorme/PlateEditor) address layout and plate data handling. [MTPHandler](https://github.com/FAIRChemistry/MTPHandler) and [Parsley](https://github.com/ec363/parsleyapp) address parsing and enrichment. PlateAudit focuses on the three-way consistency audit and can complement normalized data from such tools. No code or data from those projects is bundled.

This is an early independent project developed with AI assistance using only synthetic examples. No human validation of instrument/assay performance is claimed. MIT licensed.
