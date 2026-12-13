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
05_rules.md                   Project rules and validation requirements
decisions.md                  Recorded project decisions
pyproject.toml                Python package metadata and dependencies
README.md                     Setup, generation and database commands
DATA_GENERATION_GUIDE.md      Generated data relationships, fields and limitations
20258111683941732Tariff-2025-26.pdf  FBR tariff PDF used for HS extraction

data/<run-name>/               Generated output; ignored by Git
  master.sqlite3               SQLite master database
  run_report.json              Run counts, config hash and validation result
  csv/                          Visible document CSVs and invoice_flat.csv
    hidden/                     Evaluation labels, mutation log and split
```

`config.yaml` is the active generator configuration; approved catalogue rows
are already merged there. The generator does not load the tariff PDF at run
time. Generated datasets are kept locally under `data/` and are excluded from
Git; clone the repository and generate them again when needed.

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
permits **200 shipments, seed 0** (small smoke run) and **5,000 shipments,
seed 0** (full run). The shipment count is the number of base shipments; each
run also includes altered and duplicate submissions, plus fixed-seed synthetic
party-name and quantity variants sampled from clean train/validation rows.
Other shipment counts and seeds are blocked unless separately authorized and
added to the configuration allowlist.

## Generate and validate data

Run commands from the repository root in PowerShell. After installing the
project as described above, use `python -m arve`. Preflight checks the config
and authorization without generating files. Generate always requires a new, absent output directory and never overwrites
existing data.

### 1. Check an authorized run

For the small 200-shipment smoke run:

```powershell
python -m arve preflight --config config.yaml --shipments 200 --seed 0
```

For the full 5,000-shipment run:

```powershell
python -m arve preflight --config config.yaml --shipments 5000 --seed 0
```

### 2. Generate the smoke dataset (200 shipments)

```powershell
python -m arve generate --config config.yaml --shipments 200 --seed 0 --output data\smoke_200_seed_0
```

### 3. Generate the full dataset (5,000 shipments)

On a fresh clone, generate the authorized full run with:

```powershell
python -m arve generate --config config.yaml --shipments 5000 --seed 0 --output data\seed_0
```

The existing local `data\seed_0` directory, if present, means this command
will stop with `output already exists`. Do not delete or overwrite an existing
run to bypass that safeguard. For an explicitly authorized replacement, first
generate and validate to a separate candidate directory, then switch the
directories only after validation succeeds.

Every generated dataset receives the same development-only augmentation:
round-half-up 3% of clean, non-duplicate train invoices and 3% of clean,
non-duplicate validation invoices are copied for each alteration type.
Party-name and quantity sources are disjoint within each split. The copies
retain their source family and split, receive new submission IDs, and are
labelled as synthetic. Test families are never sampled or augmented.
Quantity variants edit invoice lines and recalculate invoice totals; supporting
documents remain unchanged. The run report and hidden labels record synthetic
provenance.

The current local `data\seed_0` contains 5,485 submissions: 4,474 clean, 748
altered (including 222 synthetic development rows), and 263 duplicates.
Synthetic counts are 166 in train, 56 in validation, and none in test. The
pre-augmentation dataset was preserved at
`data\seed_0_before_synthetic_augmentation` as a local rollback copy.

### 4. Validate the SQLite database and CSV exports

For the 5,000-shipment run:

```powershell
python -m arve validate --config config.yaml --shipments 5000 --seed 0 --database data\seed_0\master.sqlite3 --exports data\seed_0\csv
```

For the 200-shipment smoke run:

```powershell
python -m arve validate --config config.yaml --shipments 200 --seed 0 --database data\smoke_200_seed_0\master.sqlite3 --exports data\smoke_200_seed_0\csv
```

Validation checks the database and, when `--exports` is supplied, checks the
visible and hidden CSV files against it. A successful generate command also
runs this validation before publishing the output directory.

Each run directory contains:

- `master.sqlite3`: SQLite database with document tables, relationships,
  internal metadata, and hidden evaluation data.
- `run_report.json`: generated counts, configuration hash and integrity result.
- `csv/`: visible document CSVs and `invoice_flat.csv`.
- `csv/hidden/`: labels, mutation log and family split assignments. These are
  evaluation-only data; do not use them as model input features.

### Inspect the SQLite database

Python's standard library includes the SQLite client, so no separate database
installation is needed. To list tables and read a row count in an interactive
Python session:

```powershell
python
```

```python
import sqlite3

connection = sqlite3.connect(r"data\seed_0\master.sqlite3")
connection.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
).fetchall()
connection.execute("SELECT COUNT(*) FROM submissions").fetchone()
connection.close()
```

To print the number of submissions directly from PowerShell:

```powershell
python -c "import sqlite3; c=sqlite3.connect(r'data\seed_0\master.sqlite3'); print(c.execute('SELECT COUNT(*) FROM submissions').fetchone()[0]); c.close()"
```

Use the corresponding path under `data\smoke_200_seed_0` when inspecting the
smoke dataset. The complete schema, relationships, output fields and run
limitations are described in [DATA_GENERATION_GUIDE.md](DATA_GENERATION_GUIDE.md).

## Train the Validation Checker

To install the optional modeling dependencies and run the split-safe training
and evaluation pipeline after generating `data\seed_0`:

```powershell
python -m pip install -e ".[modeling]"
jupyter nbconvert --to notebook --execute notebooks\preprocess_features.ipynb --output-dir notebooks\output
jupyter nbconvert --to notebook --execute notebooks\eda.ipynb --output-dir notebooks\output
python notebooks\train_validation_checker.py
```

The preprocessing and EDA notebooks read only train and validation. Synthetic
party-name and quantity variants already exist as submissions in the generated
database; the trainer does not create another copy. It recomputes features from
the raw documents and compares a baseline excluding `is_synthetic` rows with
the full augmented development set. The generator leaves supporting documents
unchanged and updates invoice line totals and invoice totals for quantity edits.

The script fits both a no-synthetic baseline and an augmented model for
Logistic Regression, Random Forest, and XGBoost. Hyperparameters are selected
using five-fold `StratifiedGroupKFold` on train plus validation, grouped by
`family_id`; the decision threshold is selected from pooled out-of-fold F1.
The baseline excludes rows labelled synthetic, while the augmented run uses
all generated train/validation rows. Only after all six models and thresholds
are fixed does the trainer read test data for final aggregate evaluation. It
does not save test rows, features, or predictions.

The classifier predicts altered invoices only. Duplicate submissions remain
negative examples, and duplicate-detection features are excluded. In the base
dataset, the family-based test split contains two alteration types held out
from train and validation: quantity-changed and party-name-changed. Synthetic
rows add these types to augmented development data without sharing families
across CV folds or with test. The output reports their recall both individually
and as previously unseen types relative to the base data.

Before model scoring, the hybrid checker flags a normalized party-name
mismatch (`seller_match`, `buyer_match`, `consignee_match`, or name similarity
below 1) or a quantity mismatch (`qty_diff != 0` or `max_abs_qty_rel > 1e-9`).
Other rows proceed to the model. Rule-only and hybrid results are reported
alongside model-only metrics. Synthetic positives make the party/quantity
rules observable during development, but their performance on synthetic data
does not establish performance on real alterations.

The script writes augmented development features, the synthetic mutation log,
grouped-CV folds, class distributions, baseline-versus-augmented model metrics,
test metrics, per-alteration recall, and previously-seen/unseen recall under
`notebooks\output\`. The metrics include precision, recall, F1, average-
precision PR-AUC, false-positive rate, and confusion-matrix counts.

## Check Python syntax

```powershell
python -m compileall -q arve
```

## Authorizing another run

Do not run seeds 1–4 or another shipment count without new authorization.
To authorize one:

1. Obtain the owner's explicit approval, including the shipment count, seed,
   output location and whether that run may be repeated.
2. Record the approval and scope in `decisions.md`.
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

