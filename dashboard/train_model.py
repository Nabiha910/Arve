"""Train the Random Forest validation checker once and save a reusable bundle.

Reuses existing code from arve/ and notebooks/train_validation_checker.py.
Never modifies data/seed_0/master.sqlite3 or the generator.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys

import joblib
import numpy as np

# SHAP explains how much each feature pushed the model score toward altered or clean.
# We precompute global SHAP values once here so the dashboard charts load instantly.
import shap

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arve.config import load_config
from arve.normalization import Normalizer
from arve.validation_data import load_development_documents
from arve.validation_features import build_validation_features
from notebooks.train_validation_checker import (
    BEST_MODEL_NAME,
    CONFIG_PATH,
    DATABASE_PATH,
    assemble_development_frame,
    fit_development_models,
    validate_synthetic_rows,
)

MODEL_DIR = ROOT / "models"
MODEL_BUNDLE_PATH = MODEL_DIR / "rf_validation_bundle.joblib"
GLOBAL_SHAP_SAMPLE_SIZE = 400
RANDOM_STATE = 42


def _extract_positive_shap(raw_shap, classes) -> np.ndarray:
    pos_idx = int(np.flatnonzero(classes == 1)[0])
    if isinstance(raw_shap, list):
        return np.asarray(raw_shap[pos_idx])
    arr = np.asarray(raw_shap)
    if arr.ndim == 3:
        return arr[:, :, pos_idx]
    return arr


def _extract_base_value(expected_value, classes) -> float:
    pos_idx = int(np.flatnonzero(classes == 1)[0])
    vals = np.asarray(expected_value).reshape(-1)
    if vals.size == 1:
        return float(vals[0])
    return float(vals[pos_idx])


def main() -> None:
    print("Loading config and train/val documents (test split untouched)...")
    config = load_config(CONFIG_PATH).data
    normalizer = Normalizer(config)
    flat, line_items, dev_labels = load_development_documents(DATABASE_PATH)
    validate_synthetic_rows(dev_labels)

    _, _, feature_rows = build_validation_features(flat, line_items, normalizer)
    features = [col for col in feature_rows.columns if col != "submission_id"]
    development = assemble_development_frame(dev_labels, feature_rows, features)

    print(f"Training models on {len(development)} train+val rows with {len(features)} features...")
    fitted = fit_development_models(development, features)
    rf_bundle = fitted[BEST_MODEL_NAME]
    estimator = rf_bundle["estimator"]
    threshold = float(rf_bundle["threshold"])

    print("Precomputing global SHAP values on a fixed dev sample...")
    sample_n = min(GLOBAL_SHAP_SAMPLE_SIZE, len(development))
    sample_df = development[features].sample(n=sample_n, random_state=RANDOM_STATE)
    x_imputed = estimator.named_steps["imputer"].transform(sample_df)
    classifier = estimator.named_steps["model"]

    explainer = shap.TreeExplainer(classifier)
    raw_shap = explainer.shap_values(x_imputed)
    shap_values = _extract_positive_shap(raw_shap, classifier.classes_)
    base_value = _extract_base_value(explainer.expected_value, classifier.classes_)

    bundle = {
        "model_name": BEST_MODEL_NAME,
        "estimator": estimator,
        "threshold": threshold,
        "features": features,
        "parameters": rf_bundle["parameters"],
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "global_shap_values": shap_values.astype(np.float32),
        "global_shap_data": x_imputed.astype(np.float32),
        "global_shap_base_value": base_value,
    }

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_BUNDLE_PATH)
    print(f"Saved model bundle to {MODEL_BUNDLE_PATH}")
    print(f"Model={BEST_MODEL_NAME} | Threshold={threshold:.4f} | Features={len(features)} | SHAP sample={sample_n}")


if __name__ == "__main__":
    main()
