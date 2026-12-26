# ARVE — Trade Finance Document Validation & Fraud Detection

ARVE is a synthetic trade-finance document pipeline and bank officer decision dashboard. It generates multi-document trade shipments (invoices, purchase orders, packing lists, transport documents, customs declarations, and financial instruments), detects altered documents using a Random Forest classifier with SHAP explainability, flags duplicate or cross-bank resubmissions using MinHash/LSH, and persists officer approvals and rejections.

---

## Key Features

- **Synthetic Trade Dataset Generator (`arve`)**: Generates normalized and noise-injected trade shipments with SQLite (`master.sqlite3`) and CSV exports, plus independent integrity validation.
- **Cross-Document Validation Model**: Extracts 33 cross-document and line-item features (`arve/validation_features.py`) and trains a split-safe Random Forest classifier (`dashboard/train_model.py`) using `StratifiedGroupKFold` grouped by `family_id`.
- **Duplicate & Resubmission Detection**: Uses `MinHash` + `MinHashLSH` (`LSH=0.60`, `ACCEPT=0.80`) over shared normalized fields to flag exact copies, near copies, and cross-bank resubmissions against historical and active non-rejected invoices.
- **Bank Officer Dashboard (`app.py`)**:
  - Bank-scoped login (`BANK001`–`BANK014`) where each bank sees only its own queue.
  - Manual invoice & line-item entry with **Fill sample** (`test` split) and **Duplicate sample** helpers.
  - Single or batch validation with cross-document mismatch checks, duplicate match details, Top 5 SHAP reasons, and interactive **Waterfall**, **Global Importance**, and **Beeswarm** plots.
  - **Approve** / **Reject** workflow that removes decided invoices from the active queue and automatically saves them to separate SQLite tables (`approved_invoices`, `rejected_invoices`) and CSV files (`dashboard_data/approved_invoices.csv`, `dashboard_data/rejected_invoices.csv`).

---

## Prerequisites

- Python **3.11+**
- Windows PowerShell (or equivalent shell)

---

## Setup & Installation

```powershell
git clone <your-repo-url>
cd arve

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[modeling]"
python -m pip install streamlit datasketch
```

---

## Usage (Run in Order)

### 1. Generate the Dataset *(skip if `data\seed_0` already exists)*
```powershell
python -m arve generate --config config.yaml --shipments 5000 --seed 0 --output data\seed_0
```

Optional validation of the generated database and CSV exports:
```powershell
python -m arve validate --config config.yaml --shipments 5000 --seed 0 --database data\seed_0\master.sqlite3 --exports data\seed_0\csv
```

### 2. Train & Save the Model
- *(Optional)* Run the full model comparison (Logistic Regression, Random Forest, XGBoost) and write test metrics to `notebooks\output\validation_checker_test_metrics.csv`:
  ```powershell
  python notebooks\train_validation_checker.py
  ```
- Train the Random Forest model once on `train + val` and save `models\rf_validation_bundle.joblib`:
  ```powershell
  python dashboard\train_model.py
  ```

### 3. Launch the Bank Officer Dashboard
```powershell
python -m streamlit run app.py
```

Open `http://localhost:8501` in your browser and log in with any Bank ID from `data\seed_0\csv\banks.csv`.

---

## Project Structure

```text
arve/
├── app.py                         # Streamlit Bank Officer Dashboard
├── config.yaml                    # Generator configuration and HS tariff catalogue
├── pyproject.toml                 # Package metadata and dependencies
├── DATA_GENERATION_GUIDE.md       # Generated schema, relationships, and limitations
├── arve/                          # Core generator, normalizer, feature builder, validator
│   ├── cli.py                     # CLI entry points (preflight, generate, validate)
│   ├── generator.py               # Synthetic shipment & mutation generator
│   ├── normalization.py           # Shared date, party, description, and numeric normalization
│   ├── schema.py                  # SQLite schema and visible/hidden CSV allowlists
│   ├── storage.py                 # SQLite and CSV persistence
│   ├── validation.py              # Independent dataset integrity checks
│   ├── validation_data.py         # Split-safe train/val and test loaders
│   └── validation_features.py     # 33 cross-document & line-item features
├── dashboard/                     # Dashboard backend modules
│   ├── train_model.py             # Trains RF once and saves models/rf_validation_bundle.joblib
│   ├── db.py                      # Separate SQLite DB & auto-exported Approved/Rejected CSVs
│   ├── duplicate_checker.py       # MinHash + LSH duplicate detection
│   └── form_schema.py             # Required invoice_flat and line_item fields
├── notebooks/
│   ├── train_validation_checker.py
│   ├── arve_duplicate_detection (1).ipynb
│   ├── eda.ipynb
│   └── preprocess_features.ipynb
├── data/                          # Generated datasets (gitignored)
├── dashboard_data/                # Officer SQLite DB, approved_invoices.csv, rejected_invoices.csv
└── models/                        # Saved Random Forest model bundle
```

---

## Data & Modeling Notes

- `data\seed_0\csv\hidden\` contains evaluation-only labels (`labels.csv`, `mutation_log.csv`, `split.csv`) and is never used as model features or displayed in the dashboard.
- `python -m arve generate` will not overwrite an existing output directory.
- Authorized generation runs are controlled in `config.yaml` (`counts.authorized_runs`, currently `(200, 0)` and `(5000, 0)`).
- Check Python syntax across the project anytime with:
  ```powershell
  python -m compileall -q arve dashboard app.py
  ```
