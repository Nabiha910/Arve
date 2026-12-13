"""Compare baseline and synthetically augmented validation-checker models."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd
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


def mismatch_rule_flags(frame: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    party_mismatch = (
        (frame["seller_match"] == 0)
        | (frame["buyer_match"] == 0)
        | (frame["consignee_match"] == 0)
        | (frame["seller_sim_min"] < 1.0)
        | (frame["buyer_sim_min"] < 1.0)
    )
    quantity_mismatch = (frame["qty_diff"] != 0) | (frame["max_abs_qty_rel"] > 1e-9)
    return party_mismatch, quantity_mismatch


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
    frame: pd.DataFrame, features: list[str], dataset: str
) -> tuple[dict[str, dict[str, Any]], pd.DataFrame]:
    if set(frame["split"]) != {"train", "val"}:
        raise ValueError(f"{dataset} training data must contain only train and val.")
    if frame["submission_id"].duplicated().any():
        raise ValueError(f"{dataset} training submission IDs are not unique.")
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
    metric_rows = []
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
        cv_metrics = measure(target, best_oof, threshold)
        total_positive_weight = float((target == 0).sum() / (target == 1).sum())
        final_model = build_estimator(
            model_name, best_parameters, total_positive_weight
        )
        final_model.fit(x, target)
        fitted[model_name] = {
            "estimator": final_model,
            "threshold": threshold,
            "parameters": best_parameters,
            "cv_mean_pr_auc": best_mean_ap,
            "cv_std_pr_auc": float(np.std(best_fold_scores, ddof=1)),
            "cv_oof_pr_auc": cv_metrics["pr_auc_average_precision"],
            "cv_f1": cv_metrics["f1"],
            "cv_precision": cv_metrics["precision"],
            "cv_recall": cv_metrics["recall"],
        }
        metric_rows.append(
            {
                "dataset": dataset,
                "model": model_name,
                "selected_parameters": json.dumps(best_parameters, sort_keys=True),
                "threshold_from_oof_f1": threshold,
                "feature_count": len(features),
                "cv_folds": len(folds),
                "cv_rows": len(frame),
                "cv_families": groups.nunique(),
                "cv_positive_prevalence": float(target.mean()),
                "cv_mean_pr_auc": best_mean_ap,
                "cv_std_pr_auc": float(np.std(best_fold_scores, ddof=1)),
                **{f"cv_{key}": value for key, value in cv_metrics.items()},
            }
        )
    return fitted, pd.DataFrame(metric_rows)


def final_test_evaluation(
    test: pd.DataFrame,
    test_features: pd.DataFrame,
    baseline_models: dict[str, dict[str, Any]],
    augmented_models: dict[str, dict[str, Any]],
    features: list[str],
    baseline_development: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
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
    party_flags, quantity_flags = mismatch_rule_flags(test_frame)
    rule_flags = party_flags | quantity_flags
    rule_metrics = measure(target, rule_flags.astype(float).to_numpy(), 0.5)
    metric_rows = [
        {
            "dataset": "shared_rules",
            "model": "Mismatch rules",
            "approach": "rules_only",
            "threshold": np.nan,
            **rule_metrics,
        }
    ]
    type_rows = []
    models_by_dataset = {
        "baseline": baseline_models,
        "augmented": augmented_models,
    }
    for dataset, models in models_by_dataset.items():
        for model_name, bundle in models.items():
            probabilities = bundle["estimator"].predict_proba(
                test_frame[features]
            )[:, 1]
            threshold = float(bundle["threshold"])
            model_predictions = probabilities >= threshold
            for approach, predictions in (
                ("model_only", model_predictions),
                ("model_plus_rules", model_predictions | rule_flags.to_numpy()),
            ):
                if approach == "model_plus_rules":
                    scores = np.where(rule_flags.to_numpy(), 1.0, probabilities)
                else:
                    scores = probabilities
                metrics = measure(target, scores, threshold)
                metric_rows.append(
                    {
                        "dataset": dataset,
                        "model": model_name,
                        "approach": approach,
                        "threshold": threshold,
                        **metrics,
                    }
                )
                evaluated = test_frame[["alteration_type"]].copy()
                evaluated["target"] = target.to_numpy()
                evaluated["prediction"] = predictions.astype(int)
                positives = evaluated.loc[evaluated["target"] == 1]
                for alteration_type, group in positives.groupby(
                    "alteration_type", dropna=False
                ):
                    positive_count = len(group)
                    caught = int(group["prediction"].sum())
                    type_rows.append(
                        {
                            "dataset": dataset,
                            "model": model_name,
                            "approach": approach,
                            "alteration_type": alteration_type,
                            "test_positives": positive_count,
                            "caught": caught,
                            "missed": positive_count - caught,
                            "recall": caught / positive_count if positive_count else np.nan,
                        }
                    )

    positives = test_frame.loc[target == 1, ["alteration_type"]].copy()
    positives["prediction"] = rule_flags.loc[target == 1].astype(int).to_numpy()
    for alteration_type, group in positives.groupby("alteration_type", dropna=False):
        positive_count = len(group)
        caught = int(group["prediction"].sum())
        type_rows.append(
            {
                "dataset": "shared_rules",
                "model": "Mismatch rules",
                "approach": "rules_only",
                "alteration_type": alteration_type,
                "test_positives": positive_count,
                "caught": caught,
                "missed": positive_count - caught,
                "recall": caught / positive_count if positive_count else np.nan,
            }
        )

    seen_types = set(
        baseline_development.loc[
            (baseline_development["y_altered"] == 1)
            & baseline_development["alteration_type"].notna(),
            "alteration_type",
        ]
    )
    status_rows = []
    for row in type_rows:
        status_rows.append(
            {
                **row,
                "status_before_augmentation": (
                    "seen" if row["alteration_type"] in seen_types else "unseen"
                ),
            }
        )
    by_type = pd.DataFrame(status_rows)
    seen_unseen_rows = []
    for keys, group in by_type.groupby(
        ["dataset", "model", "approach", "status_before_augmentation"]
    ):
        dataset, model, approach, status = keys
        total = int(group["test_positives"].sum())
        caught = int(group["caught"].sum())
        metric = next(
            row
            for row in metric_rows
            if row["dataset"] == dataset
            and row["model"] == model
            and row["approach"] == approach
        )
        seen_unseen_rows.append(
            {
                "dataset": dataset,
                "model": model,
                "approach": approach,
                "status_before_augmentation": status,
                "test_positives": total,
                "caught": caught,
                "missed": total - caught,
                "recall": caught / total if total else np.nan,
                "test_fp": metric["fp"],
                "test_false_positive_rate": metric["false_positive_rate"],
            }
        )
    return (
        pd.DataFrame(metric_rows),
        by_type,
        pd.DataFrame(seen_unseen_rows),
    )


def compare_results(
    baseline_cv: pd.DataFrame,
    augmented_cv: pd.DataFrame,
    test_metrics: pd.DataFrame,
) -> pd.DataFrame:
    old_test = test_metrics.loc[
        (test_metrics["dataset"] == "baseline")
        & (test_metrics["approach"] == "model_only")
    ].set_index("model")
    new_test = test_metrics.loc[
        (test_metrics["dataset"] == "augmented")
        & (test_metrics["approach"] == "model_only")
    ].set_index("model")
    old_cv = baseline_cv.set_index("model")
    new_cv = augmented_cv.set_index("model")
    rows = []
    for model_name in old_cv.index:
        old_cv_row = old_cv.loc[model_name]
        new_cv_row = new_cv.loc[model_name]
        old_test_row = old_test.loc[model_name]
        new_test_row = new_test.loc[model_name]
        row: dict[str, Any] = {"model": model_name}
        for prefix, source in (("baseline_cv", old_cv_row), ("augmented_cv", new_cv_row)):
            for metric in (
                "cv_mean_pr_auc",
                "cv_std_pr_auc",
                "threshold_from_oof_f1",
                "cv_precision",
                "cv_recall",
                "cv_f1",
                "cv_pr_auc_average_precision",
            ):
                row[f"{prefix}_{metric}"] = source[metric]
        for prefix, source in (
            ("baseline_test", old_test_row),
            ("augmented_test", new_test_row),
        ):
            for metric in (
                "threshold",
                "precision",
                "recall",
                "f1",
                "pr_auc_average_precision",
                "false_positive_rate",
                "tn",
                "fp",
                "fn",
                "tp",
            ):
                row[f"{prefix}_{metric}"] = source[metric]
        for metric in (
            "precision",
            "recall",
            "f1",
            "pr_auc_average_precision",
            "false_positive_rate",
        ):
            row[f"test_delta_{metric}"] = (
                row[f"augmented_test_{metric}"] - row[f"baseline_test_{metric}"]
            )
        rows.append(row)
    return pd.DataFrame(rows)


def class_distribution(
    baseline: pd.DataFrame, augmented: pd.DataFrame
) -> pd.DataFrame:
    rows = []
    for dataset, frame in (("baseline", baseline), ("augmented", augmented)):
        for split, subset in frame.groupby("split"):
            altered = int(subset["y_altered"].sum())
            duplicates = int(subset["y_duplicate"].sum())
            rows.append(
                {
                    "dataset": dataset,
                    "split": split,
                    "submissions": len(subset),
                    "families": subset["family_id"].nunique(),
                    "altered": altered,
                    "clean": len(subset) - altered - duplicates,
                    "duplicate_negative": duplicates,
                    "altered_prevalence": altered / len(subset),
                    "synthetic_rows": int(subset["is_synthetic"].sum()),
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
        if source_sets[SYNTHETIC_TYPES[0]] & source_sets[SYNTHETIC_TYPES[1]]:
            raise ValueError("Party and quantity sources must be disjoint.")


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
    augmented_ids = set(development_labels["submission_id"])
    original_labels = development_labels.loc[
        development_labels["is_synthetic"] == 0
    ].copy()
    original_ids = set(original_labels["submission_id"])
    original_flat = flat.loc[flat["submission_id"].isin(original_ids)].copy()
    original_lines = line_items.loc[
        (line_items["doc_type"] != "invoice")
        | line_items["submission_id"].isin(original_ids)
    ].copy()
    _, _, baseline_feature_rows = build_validation_features(
        original_flat, original_lines, normalizer
    )
    _, _, augmented_feature_rows = build_validation_features(
        flat, line_items, normalizer
    )
    if baseline_feature_rows.columns.tolist() != augmented_feature_rows.columns.tolist():
        raise ValueError("Baseline and augmented feature schemas do not match.")
    features = [
        column
        for column in augmented_feature_rows.columns
        if column != "submission_id"
    ]
    if not features:
        raise ValueError("No validation features were generated.")
    baseline = assemble_development_frame(
        original_labels, baseline_feature_rows, features
    )
    augmented = assemble_development_frame(
        development_labels, augmented_feature_rows, features
    )
    if set(baseline["submission_id"]) != original_ids:
        raise ValueError("Baseline rows differ from original train/validation rows.")
    if set(augmented["submission_id"]) != augmented_ids:
        raise ValueError("Augmented feature rows differ from the generated database.")

    baseline_models, baseline_cv = fit_development_models(
        baseline, features, "baseline"
    )
    augmented_models, augmented_cv = fit_development_models(
        augmented, features, "augmented"
    )

    # Test documents are first queried after both model sets and thresholds are fixed.
    test_flat, test_lines, test_labels = load_test_documents(args.database)
    if set(test_labels["family_id"]).intersection(set(augmented["family_id"])):
        raise ValueError("A test family overlaps train/validation.")
    _, _, test_features = build_validation_features(
        test_flat, test_lines, normalizer
    )
    test_metrics, test_by_type, seen_unseen = final_test_evaluation(
        test_labels,
        test_features,
        baseline_models,
        augmented_models,
        features,
        baseline,
    )
    comparisons = compare_results(baseline_cv, augmented_cv, test_metrics)
    distributions = class_distribution(baseline, augmented)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparisons.to_csv(
        args.output_dir / "validation_checker_augmentation_model_comparison.csv",
        index=False,
    )
    test_metrics.to_csv(
        args.output_dir / "validation_checker_augmentation_test_metrics.csv",
        index=False,
    )
    test_by_type.to_csv(
        args.output_dir / "validation_checker_augmentation_test_by_type.csv",
        index=False,
    )
    seen_unseen.to_csv(
        args.output_dir / "validation_checker_augmentation_seen_unseen.csv",
        index=False,
    )

    print("Both baselines use only original train/validation rows.")
    print("The augmented run reads generated, fixed-seed 3% synthetic copies per split.")
    print(
        "Model/threshold selection uses five-fold StratifiedGroupKFold by family; "
        "test is read only after fitting."
    )
    print("\nDevelopment class distribution:")
    print(distributions.to_string(index=False, float_format=lambda value: f"{value:.4f}"))
    print("\nBaseline versus augmented test metrics (model only):")
    print(
        comparisons[
            [
                "model",
                "baseline_test_precision",
                "augmented_test_precision",
                "baseline_test_recall",
                "augmented_test_recall",
                "baseline_test_f1",
                "augmented_test_f1",
                "baseline_test_pr_auc_average_precision",
                "augmented_test_pr_auc_average_precision",
                "baseline_test_false_positive_rate",
                "augmented_test_false_positive_rate",
            ]
        ].to_string(index=False, float_format=lambda value: f"{value:.4f}")
    )
    print("\nTest recall by alteration type, with original seen/unseen status:")
    print(
        test_by_type.loc[test_by_type["approach"] == "model_only"][
            [
                "dataset",
                "model",
                "alteration_type",
                "status_before_augmentation",
                "test_positives",
                "caught",
                "missed",
                "recall",
            ]
        ].to_string(index=False, float_format=lambda value: f"{value:.4f}")
    )
    print(
        "\nNo per-row test features or predictions were written. Aggregate outputs: "
        f"{args.output_dir}"
    )


if __name__ == "__main__":
    main()
