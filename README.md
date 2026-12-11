# Synthetic trade-documents 
ARVE uses synthetic structured trade-document records, writes a SQLite
master and explicit visible/hidden CSV exports, and independently validates
the result. It does not read real trade records or connect to live services.
See the [self-contained data guide](DATA_GENERATION_GUIDE.md) for the generated
run's relationships, configured and achieved distributions, fields, labels and
limitations.

## Requirements and installation

- Python **3.11 or newer** (`pyproject.toml` declares `>=3.11`).
- PyYAML **6.0.2 or newer and below 7** (the project installs this dependency).

From PowerShell at the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

The `python -m arve` commands below also work from the repository root after
installing the project dependencies.

## Folder and file layout

```text
arve/                         
  allocation.py               Exact quotas and weighted sampling
  cli.py                      preflight, generate and validate commands
  config.py                   Safe YAML loading, provenance and preflight checks
  generator.py                Synthetic party, shipment and document generation
  normalization.py            Shared normalization for generation/validation
  schema.py                   SQLite schema and visible/hidden CSV allowlists
  storage.py                  SQLite persistence and CSV/JSON output
  validation.py               Independent integrity validation

config.yaml                   Active configuration and approved HS catalogue
hs_catalogue.yaml             
pyproject.toml                Python package metadata and dependencies
README.md                     Setup, commands and run authorization
DATA_GENERATION_GUIDE.md      Complete guide to the 5,000-shipment seed-0 output
LEARNING.md                   Project implementation concepts and lessons
00_README.md                  Moved to docs/spec_archive/00_README.md
01_documents_fields.md        Document field background
02_tables.md                  Original table background
03_option_lists.md             Source option-list context
04_distributions.md            Initial distribution context
05_rules.md                    Initial validation and workflow rules
06_decisions.md                Earlier decisions and open items
07_addendum.md                 Current WP1 overrides and run authorization
20258111683941732Tariff-2025-26.pdf  FBR tariff PDF used for HS extraction
docs/spec_archive/             Archived catalogue inputs
  hs_catalogue.yaml            Approved catalogue source copy
  catalogue_candidates.csv     Extracted tariff candidates
data/seed_0/                   Authorized 5,000-shipment, seed-0 output
  master.sqlite3               SQLite master
  run_report.json              Run counts, configuration inputs and validation
  csv/                          Visible table CSVs and invoice_flat.csv
    hidden/                     labels.csv, mutation_log.csv and split.csv
smoke_200_seed_0/              Existing 200-shipment fixture output
```

The guide and this README are user-facing documentation. Files `01`–`07` and
the archived inputs preserve the project specification and its provenance.
`config.yaml` is the active generator configuration; approved catalogue rows
are already merged there. The generator does not load the candidate CSV.
The root `hs_catalogue.yaml` is a hard link to
`docs/spec_archive/hs_catalogue.yaml`, retained because the existing test
fixture reads that root path.

## Configuration and provenance

`config.yaml` contains the following main sections:

| Section | Purpose |
|---|---|
| `scope` | Enabled scope; Form-E and registry are disabled. |
| `counts` | Base counts, exact allocation rules and `authorized_runs`. |
| `split` | Family split proportions and held-out alteration types. |
| `parties` | Exporter/importer counts, exporter skew and relationships. |
| `lines` | Invoice line-count weights and catalogue-cap policy. |
| `catalogues` | Approved HS codes, descriptions, units and tariff pages. |
| `sampling` | Category, quantity/price, destination, currency, payment, Incoterm, transport and port settings. |
| `fx_rates` | Placeholder USD conversion rates. |
| `dates` | Date range, offsets, lead time and due-date limits. |
| `charges` | Freight, insurance and other-charge rules. |
| `packaging` | Placeholder packaging weights/units, gross-weight range and dimensions. |
| `names`, `noise` | Synthetic word lists, suffixes and formatting-noise rates. |
| `mutations`, `duplicates` | Alteration and duplicate semantics, sizes and retry limits. |
| `mechanics` | Synthetic generation mechanics and uniform selection policies. |

Configuration values use `{provenance, value}` wrappers. Provenance is inherited
from a section unless a nested value has its own wrapper. The supported labels
are `verified`, `assumption`, `placeholder`, `design` and `owner_input`.
Preflight checks that required values and provenance exist; code does not add
silent configuration defaults. Quantity, price, FX and packaging values remain
placeholders, while most sampling weights are assumptions.

`counts.authorized_runs` is an explicit `owner_input` allowlist. It currently
permits **200 shipments, seed 0** and **5,000 shipments, seed 0**. The requested
5,000-shipment seed-0 output already exists at `data/seed_0`. Generation refuses
an existing output path; do not overwrite or rerun that one-time output.
Seeds 1–4 and other run sizes are blocked unless a new written authorization
is added to the addendum and the configuration allowlist.

## Commands for the authorized 5,000-shipment run

Run these from the repository root. Preflight and validation do not generate
data. The generate command is included to document the approved invocation;
it requires a **new, absent** output directory and is not to be rerun against
the existing `data/seed_0`.

Preflight:

```powershell
python -m arve preflight --config config.yaml --shipments 5000 --seed 0
```

Generate to `data/seed_0` (one-time authorized run; target must not exist):

```powershell
python -m arve generate --config config.yaml --shipments 5000 --seed 0 --output data\seed_0
```

Validate the existing database and CSV exports:

```powershell
python -m arve validate --config config.yaml --shipments 5000 --seed 0 --database data\seed_0\master.sqlite3 --exports data\seed_0\csv
```

Generation builds in a temporary sibling directory, persists SQLite and CSV
files, validates them independently, then publishes the output directory.
Successful output contains `master.sqlite3`, `run_report.json`, and `csv/`
with one visible CSV per document table, `invoice_flat.csv`, and `hidden/`
with evaluation-only labels, mutation log and split assignments.

## Tests

Run the unit and fixture suite without creating a persistent dataset:

```powershell
python -m compileall -q arve tests
python -m unittest discover -s tests -v
```

## Authorizing another run

Do not run seeds 1–4 or another shipment count without new authorization.
To authorize one:

1. Obtain the owner's explicit approval, including the shipment count, seed,
   output location and whether that run may be repeated.
2. Record the approval and scope in `07_addendum.md`.
3. Add exactly that shipment/seed pair to `counts.authorized_runs` in
   `config.yaml`, preserving the `owner_input` provenance wrapper.
4. Review any placeholder inputs that the authorization requires to be checked.
   Do not silently change other configuration values.
5. Run preflight for the approved pair. Generate only if preflight passes and
   the output path does not exist; then validate the output.

An allowlist entry alone is not authorization. Do not edit the existing
5,000-shipment output in place.

## Common errors

| Error/result | Meaning |
|---|---|
| `run.shipments` or `run.seed` preflight finding | The requested pair is not authorized by the configured allowlist. |
| Missing provenance or configuration finding | A required setting is missing, malformed or lacks an accepted provenance value. |
| `output already exists` | Generation will not overwrite an existing dataset. Select a separately authorized absent path; do not remove an existing run to bypass this safeguard. |
| `... failed after retries` | A mutation could not be made valid under its rules. Generation stops rather than silently skipping the case. |
| `generated dataset failed independent validation` | The generated SQLite or exported CSV data failed an integrity check; inspect the reported findings. |
| `FileNotFoundError` for database or exports | The validate command's input path is wrong or the required output has not been generated. |
| PyYAML import/package error | Install the project requirements with `python -m pip install -e .`. |

