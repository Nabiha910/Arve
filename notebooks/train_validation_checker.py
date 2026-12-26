"""Train and evaluate validation-checker models on the generated dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd
import shap
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arve.augmentation import (
    SYNTHETIC_TYPES,
    synthetic_copy_count,
)
from arve.config import load_config
from arve.normalization import Normalizer
from arve.validation_data import (
    load_development_documents,
    load_test_documents,
)
from arve.validation_features import build_validation_features


DATABASE_PATH = ROOT / "data" / "seed_0" / "master.sqlite3"
CONFIG_PATH = ROOT / "config.yaml"
OUTPUT_DIR = ROOT / "notebooks" / "output"
RANDOM_STATE = 42
CV_FOLDS = 5
BEST_MODEL_NAME = "Random Forest"


def build_estimator(
    model_name: str, parameters: dict[str, Any], positive_weight: float
) -> Pipeline:
    imputer = ("imputer", SimpleImputer(strategy="median"))
    if model_name == "Logistic Regression":
        return Pipeline(
            [
                imputer,
                ("scaler", StandardScaler()),
                (
                    "model",
                    LogisticRegression(
                        class_weight="balanced",
                        max_iter=3000,
                        random_state=RANDOM_STATE,
                        **parameters,
                    ),
                ),
            ]
        )
    if model_name == "Random Forest":
        return Pipeline(
            [
                imputer,
                (
                    "model",
                    RandomForestClassifier(
                        class_weight="balanced",
                        n_jobs=-1,
                        random_state=RANDOM_STATE,
                        **parameters,
                    ),
                ),
            ]
        )
    if model_name == "XGBoost":
        return Pipeline(
            [
                imputer,
                (
                    "model",
                    XGBClassifier(
                        objective="binary:logistic",
                        eval_metric="logloss",
                        scale_pos_weight=positive_weight,
                        n_jobs=1,
                        random_state=RANDOM_STATE,
                        tree_method="hist",
                        **parameters,
                    ),
                ),
            ]
        )
    raise ValueError(f"Unknown model: {model_name}")


def best_f1_threshold(target: pd.Series, probabilities: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(target, probabilities)
    f1_values = (
        2 * precision[:-1] * recall[:-1] / (precision[:-1] + recall[:-1] + 1e-12)
    )
    best_f1 = f1_values.max()
    tied = np.flatnonzero(np.isclose(f1_values, best_f1))
    return float(thresholds[tied[-1]])


def measure(
    target: pd.Series | np.ndarray,
    probabilities: np.ndarray,
    threshold: float,
) -> dict[str, float | int]:
    predictions = (probabilities >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(target, predictions, labels=[0, 1]).ravel()
    return {
        "precision": float(precision_score(target, predictions, zero_division=0)),
        "recall": float(recall_score(target, predictions, zero_division=0)),
        "f1": float(f1_score(target, predictions, zero_division=0)),
        "pr_auc_average_precision": float(
            average_precision_score(target, probabilities)
        ),
        "false_positive_rate": float(fp / (fp + tn)) if (fp + tn) else 0.0,
        "tn": int(tn),
        "fp": int(fp),
        "fn": int(fn),
        "tp": int(tp),
    }


def search_spaces() -> dict[str, list[dict[str, Any]]]:
    return {
        "Logistic Regression": [{"C": c} for c in (0.1, 1.0, 10.0)],
        "Random Forest": [
            {"n_estimators": 300, "max_depth": depth, "min_samples_leaf": leaf}
            for depth in (None, 10)
            for leaf in (1, 3)
        ],
        "XGBoost": [
            {
                "n_estimators": estimators,
                "max_depth": depth,
                "learning_rate": 0.05,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "reg_lambda": 1.0,
            }
            for estimators in (200, 400)
            for depth in (2, 4)
        ],
    }


def fit_development_models(
    frame: pd.DataFrame, features: list[str]
) -> dict[str, dict[str, Any]]:
    if set(frame["split"]) != {"train", "val"}:
        raise ValueError("Training data must contain only train and val.")
    if frame["submission_id"].duplicated().any():
        raise ValueError("Training submission IDs are not unique.")
    if frame[features].isna().all(axis=None):
        raise ValueError("All validation features are empty.")

    x = frame[features]
    target = frame["y_altered"].astype(int)
    groups = frame["family_id"]
    cross_validator = StratifiedGroupKFold(
        n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE
    )
    folds = list(cross_validator.split(x, target, groups))
    for fold_number, (fit_indices, holdout_indices) in enumerate(folds, start=1):
        fit_families = set(groups.iloc[fit_indices])
        holdout_families = set(groups.iloc[holdout_indices])
        if fit_families.intersection(holdout_families):
            raise ValueError(f"Family leakage detected in fold {fold_number}.")
        if target.iloc[fit_indices].nunique() != 2:
            raise ValueError(f"Fold {fold_number} fit side lacks a target class.")
        if target.iloc[holdout_indices].nunique() != 2:
            raise ValueError(f"Fold {fold_number} holdout side lacks a target class.")

    fitted: dict[str, dict[str, Any]] = {}
    for model_name, candidates in search_spaces().items():
        best_mean_ap = -1.0
        best_parameters = None
        best_oof = None
        best_fold_scores = None
        for parameters in candidates:
            oof_probabilities = np.full(len(frame), np.nan)
            candidate_fold_scores = []
            for fit_indices, holdout_indices in folds:
                fit_target = target.iloc[fit_indices]
                positive_weight = float((fit_target == 0).sum() / (fit_target == 1).sum())
                model = build_estimator(model_name, parameters, positive_weight)
                model.fit(x.iloc[fit_indices], fit_target)
                probabilities = model.predict_proba(x.iloc[holdout_indices])[:, 1]
                oof_probabilities[holdout_indices] = probabilities
                candidate_fold_scores.append(
                    float(
                        average_precision_score(
                            target.iloc[holdout_indices], probabilities
                        )
                    )
                )
            if np.isnan(oof_probabilities).any():
                raise RuntimeError(f"CV did not create OOF predictions for {model_name}.")
            mean_ap = float(np.mean(candidate_fold_scores))
            if mean_ap > best_mean_ap:
                best_mean_ap = mean_ap
                best_parameters = parameters
                best_oof = oof_probabilities
                best_fold_scores = candidate_fold_scores

        if best_parameters is None or best_oof is None or best_fold_scores is None:
            raise RuntimeError(f"No candidate was fitted for {model_name}.")
        threshold = best_f1_threshold(target, best_oof)
        total_positive_weight = float((target == 0).sum() / (target == 1).sum())
        final_model = build_estimator(
            model_name, best_parameters, total_positive_weight
        )
        final_model.fit(x, target)
        fitted[model_name] = {
            "estimator": final_model,
            "threshold": threshold,
            "parameters": best_parameters,
        }
    return fitted


def final_test_evaluation(
    test: pd.DataFrame,
    test_features: pd.DataFrame,
    models: dict[str, dict[str, Any]],
    features: list[str],
) -> pd.DataFrame:
    if set(test["split"]) != {"test"}:
        raise ValueError("Final evaluation must contain only the held-out test split.")
    test_frame = test.merge(
        test_features[["submission_id", *features]],
        on="submission_id",
        how="inner",
        validate="one_to_one",
    )
    if len(test_frame) != len(test):
        raise ValueError("Some test submissions are missing recomputed features.")
    if test_frame["submission_id"].duplicated().any():
        raise ValueError("Test submission IDs are not unique.")

    target = (test_frame["is_altered"] == "Y").astype(int)
    rows = []
    for model_name, bundle in models.items():
        probabilities = bundle["estimator"].predict_proba(
            test_frame[features]
        )[:, 1]
        threshold = float(bundle["threshold"])
        metrics = measure(target, probabilities, threshold)
        rows.append(
            {
                "Model": model_name,
                "Threshold": threshold,
                "Recall": metrics["recall"],
                "Precision": metrics["precision"],
                "Detected": metrics["tp"],
                "Missed": metrics["fn"],
                "False Positives": metrics["fp"],
            }
        )
    return pd.DataFrame(
        rows,
        columns=[
            "Model",
            "Threshold",
            "Recall",
            "Precision",
            "Detected",
            "Missed",
            "False Positives",
        ],
    )


def build_validation_results(
    test: pd.DataFrame,
    test_features: pd.DataFrame,
    models: dict[str, dict[str, Any]],
    features: list[str],
) -> pd.DataFrame:
    if set(test["split"]) != {"test"}:
        raise ValueError("Validation results must use only the held-out test split.")
    test_frame = test.merge(
        test_features[["submission_id", *features]],
        on="submission_id",
        how="inner",
        validate="one_to_one",
    )
    if len(test_frame) != len(test):
        raise ValueError("Some test submissions are missing recomputed features.")
    if test_frame["submission_id"].duplicated().any():
        raise ValueError("Test submission IDs are not unique.")

    bundle = models.get(BEST_MODEL_NAME)
    if bundle is None:
        raise ValueError(f"Best model {BEST_MODEL_NAME!r} was not fitted.")
    estimator = bundle["estimator"]
    classifier = estimator.named_steps["model"]
    model_features = estimator.named_steps["imputer"].transform(
        test_frame[features]
    )
    explainer = shap.TreeExplainer(classifier)
    raw_shap_values = explainer.shap_values(model_features)
    positive_index = int(np.flatnonzero(classifier.classes_ == 1)[0])
    if isinstance(raw_shap_values, list):
        shap_values = np.asarray(raw_shap_values[positive_index])
    else:
        shap_values = np.asarray(raw_shap_values)
        if shap_values.ndim == 3:
            shap_values = shap_values[:, :, positive_index]
    if shap_values.shape != model_features.shape:
        raise ValueError(
            "SHAP values do not match the test rows and model features."
        )

    expected_values = np.asarray(explainer.expected_value).reshape(-1)
    if expected_values.size == 1:
        shap_base_value = float(expected_values[0])
    elif expected_values.size == len(classifier.classes_):
        shap_base_value = float(expected_values[positive_index])
    else:
        raise ValueError("SHAP returned an unexpected number of base values.")

    probabilities = estimator.predict_proba(test_frame[features])[:, positive_index]
    threshold = float(bundle["threshold"])
    predictions = probabilities >= threshold
    actual = (test_frame["is_altered"] == "Y").to_numpy()
    rows = []
    top_count = min(5, len(features))
    for row_index, shap_row in enumerate(shap_values):
        top_indices = np.argsort(np.abs(shap_row))[-top_count:][::-1]
        explanations = []
        for feature_index in top_indices:
            feature_name = features[int(feature_index)]
            feature_value = test_frame.iloc[row_index][feature_name]
            if pd.isna(feature_value):
                feature_value = None
            elif isinstance(feature_value, np.generic):
                feature_value = feature_value.item()
            shap_value = float(shap_row[feature_index])
            explanations.append(
                {
                    "feature": feature_name,
                    "value": feature_value,
                    "shap_value": shap_value,
                    "effect": (
                        "toward_altered"
                        if shap_value > 0
                        else "toward_not_altered"
                        if shap_value < 0
                        else "neutral"
                    ),
                }
            )
        is_altered = bool(actual[row_index])
        is_predicted_altered = bool(predictions[row_index])
        rows.append(
            {
                "submission_id": test_frame.iloc[row_index]["submission_id"],
                "model": BEST_MODEL_NAME,
                "actual_label": (
                    "altered" if is_altered else "not_altered"
                ),
                "predicted_label": (
                    "altered" if is_predicted_altered else "not_altered"
                ),
                "predicted_probability": float(probabilities[row_index]),
                "threshold": threshold,
                "is_correct": is_altered == is_predicted_altered,
                "shap_base_value": shap_base_value,
                "top_5_shap_explanations": json.dumps(
                    explanations, ensure_ascii=True
                ),
            }
        )
    return pd.DataFrame(rows)


def assemble_development_frame(
    metadata: pd.DataFrame,
    features_frame: pd.DataFrame,
    features: list[str],
) -> pd.DataFrame:
    metadata_columns = [
        "submission_id",
        "alteration_type",
        "duplicate_type",
        "family_id",
        "split",
        "source_submission_id",
        "is_synthetic",
    ]
    frame = metadata[metadata_columns].copy()
    frame["y_altered"] = (metadata["is_altered"] == "Y").astype(int)
    frame["y_duplicate"] = (metadata["is_duplicate"] == "Y").astype(int)
    frame["label3"] = np.where(
        frame["y_duplicate"] == 1,
        "duplicate",
        np.where(frame["y_altered"] == 1, "altered", "clean"),
    )
    return frame.merge(
        features_frame[["submission_id", *features]],
        on="submission_id",
        how="inner",
        validate="one_to_one",
    )


def validate_synthetic_rows(metadata: pd.DataFrame) -> None:
    if "test" in set(metadata["split"]):
        raise ValueError("Test rows cannot enter development training.")
    originals = metadata.loc[metadata["is_synthetic"] == 0]
    synthetics = metadata.loc[metadata["is_synthetic"] == 1]
    if not synthetics["alteration_type"].isin(SYNTHETIC_TYPES).all():
        raise ValueError("Unexpected synthetic alteration type in development rows.")
    original_by_id = originals.set_index("submission_id")
    for split_name in ("train", "val"):
        clean_count = int(
            (
                (originals["split"] == split_name)
                & (originals["is_altered"] == "N")
                & (originals["is_duplicate"] == "N")
            ).sum()
        )
        expected = synthetic_copy_count(clean_count)
        source_sets = {}
        for mutation_type in SYNTHETIC_TYPES:
            selected = synthetics.loc[
                (synthetics["split"] == split_name)
                & (synthetics["alteration_type"] == mutation_type)
            ]
            if len(selected) != expected:
                raise ValueError(
                    f"Expected {expected} {mutation_type} rows in {split_name}; "
                    f"found {len(selected)}."
                )
            source_ids = set(selected["source_submission_id"])
            if len(source_ids) != len(selected):
                raise ValueError("A clean source produced repeated synthetic copies.")
            source_sets[mutation_type] = source_ids
            for _, row in selected.iterrows():
                if (
                    not isinstance(row["source_submission_id"], str)
                    or row["source_submission_id"] not in original_by_id.index
                ):
                    raise ValueError("Synthetic source submission is missing.")
                source = original_by_id.loc[row["source_submission_id"]]
                if (
                    source["split"] != split_name
                    or source["family_id"] != row["family_id"]
                    or source["is_altered"] != "N"
                    or source["is_duplicate"] != "N"
                ):
                    raise ValueError(
                        "Synthetic source is not a clean row in its family split."
                    )
        used_sources = set()
        for mutation_type in SYNTHETIC_TYPES:
            if used_sources & source_sets[mutation_type]:
                raise ValueError("Synthetic alteration sources must be disjoint.")
            used_sources.update(source_sets[mutation_type])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()

    config = load_config(args.config).data
    normalizer = Normalizer(config)
    flat, line_items, development_labels = load_development_documents(args.database)
    validate_synthetic_rows(development_labels)
    development_ids = set(development_labels["submission_id"])
    _, _, feature_rows = build_validation_features(flat, line_items, normalizer)
    features = [
        column
        for column in feature_rows.columns
        if column != "submission_id"
    ]
    if not features:
        raise ValueError("No validation features were generated.")
    development = assemble_development_frame(
        development_labels, feature_rows, features
    )
    if set(development["submission_id"]) != development_ids:
        raise ValueError("Feature rows differ from the generated development data.")
    models = fit_development_models(development, features)

    test_flat, test_lines, test_labels = load_test_documents(args.database)
    if set(test_labels["family_id"]).intersection(set(development["family_id"])):
        raise ValueError("A test family overlaps train/validation.")
    _, _, test_features = build_validation_features(
        test_flat, test_lines, normalizer
    )
    test_metrics = final_test_evaluation(
        test_labels,
        test_features,
        models,
        features,
    )
    validation_results = build_validation_results(
        test_labels,
        test_features,
        models,
        features,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    test_metrics.to_csv(
        args.output_dir / "validation_checker_test_metrics.csv",
        index=False,
    )
    validation_results.to_csv(
        args.output_dir / "validation_results.csv",
        index=False,
    )
    print(test_metrics.to_string(index=False, float_format=lambda value: f"{value:.2f}"))


if __name__ == "__main__":
    main()
