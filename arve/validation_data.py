"""Split-filtered reads for validation-checker feature generation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from .storage import invoice_flat_rows, line_items_for_splits


DEVELOPMENT_SPLITS = ("train", "val")


def _read_split_documents(
    database_path: Path, splits: tuple[str, ...]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if splits not in (DEVELOPMENT_SPLITS, ("test",)):
        raise ValueError(f"Unsupported split selection: {splits}")

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    try:
        flat = pd.DataFrame(invoice_flat_rows(connection, splits=splits))
        line_items = pd.DataFrame(line_items_for_splits(connection, splits))
        placeholders = ", ".join("?" for _ in splits)
        metadata = pd.DataFrame(
            [
                dict(row)
                for row in connection.execute(
                    f"""
                    SELECT s.submission_id, s.shipment_id, l.is_altered,
                           l.alteration_type, l.is_duplicate, l.duplicate_type,
                           l.family_id, l.split, l.is_synthetic,
                           l.source_submission_id, sh.commodity_category
                    FROM labels l
                    JOIN invoices i ON i.invoice_id = l.invoice_id
                    JOIN submissions s ON s.submission_id = i.submission_id
                    JOIN shipments sh ON sh.shipment_id = s.shipment_id
                    WHERE l.split IN ({placeholders})
                    ORDER BY s.submission_id
                    """,
                    splits,
                )
            ]
        )
    finally:
        connection.close()

    if flat.empty or line_items.empty or metadata.empty:
        raise ValueError(f"The requested {splits} data is empty.")
    if set(metadata["split"]) != set(splits):
        raise ValueError(
            f"Expected splits {splits}, got {sorted(metadata['split'].unique())}."
        )
    if set(flat["submission_id"]) != set(metadata["submission_id"]):
        raise ValueError("Flat invoice rows and split labels do not match.")
    return flat, line_items, metadata


def load_development_documents(
    database_path: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load only train and validation rows for fitting and cross-validation."""
    return _read_split_documents(database_path, DEVELOPMENT_SPLITS)


def load_test_documents(
    database_path: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load test only for final evaluation after model selection and fitting."""
    return _read_split_documents(database_path, ("test",))


def load_development_mutation_log(database_path: Path) -> pd.DataFrame:
    """Load mutation records for synthetic train/validation invoices only."""
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    try:
        rows = connection.execute(
            """
            SELECT s.submission_id, l.family_id, l.split, m.mutation_type,
                   m.field, m.old, m.new, m.change_percent, m.forced_min_step
            FROM mutation_log m
            JOIN labels l ON l.invoice_id = m.invoice_id
            JOIN invoices i ON i.invoice_id = l.invoice_id
            JOIN submissions s ON s.submission_id = i.submission_id
            WHERE l.is_synthetic = 1 AND l.split IN ('train', 'val')
            ORDER BY s.submission_id, m.mutation_id
            """
        )
        return pd.DataFrame([dict(row) for row in rows])
    finally:
        connection.close()
