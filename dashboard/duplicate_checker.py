"""Duplicate invoice checker using MinHash + LSH on the 40 shared form fields.

Adapted from notebooks/arve_duplicate_detection (1).ipynb.
Excludes the 111 synthetic development rows from the historical CSV index
and excludes Rejected dashboard invoices.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

# MinHash creates a fixed-size 128-number fingerprint for each invoice's fields.
# MinHashLSH groups similar fingerprints into buckets so we find candidates fast.
from datasketch import MinHash, MinHashLSH
import numpy as np
import pandas as pd

from dashboard.form_schema import FORM_CONTENT_COLS

NUM_PERM = 128
LSH_THRESHOLD = 0.60
ACCEPT_THRESHOLD = 0.80
MAX_OTHER_DIFF = 3

DATE_RE = re.compile(r"(date|deadline|validity)$")
PARTY_RE = re.compile(
    r"(seller|buyer|consignor|consignee|shipper|final_recipient_name|bank_name)$"
)
ID_LIKE_RE = re.compile(
    r"(_no$|^invoice_no$|number|iban|mobile|ntn|hs_code|container|reference|markings)"
)
SUFFIXES = {
    "ltd", "limited", "pvt", "private", "inc", "incorporated", "llc", "co",
    "company", "corp", "corporation", "gmbh", "sa", "bv", "plc", "smc",
    "pte", "llp", "and", "the",
}
DATE_FORMATS = (
    "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y",
    "%d %b %Y", "%d/%b/%Y", "%d-%B-%Y", "%d %B %Y",
)
NEAR_GROUPS = {
    "invoice_no": {"invoice_no"},
    "total": {"total_value"},
    "invoice_date": {"invoice_date"},
}


def _parse_date(value: Any) -> str:
    if value is None or pd.isna(value) or str(value).strip() == "":
        return "<NA>"
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return pd.to_datetime(text, format=fmt).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            pass
    return text.lower()


def _norm_text(value: Any) -> str:
    if value is None or pd.isna(value) or str(value).strip() == "":
        return "<NA>"
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def _norm_party(value: Any) -> str:
    if value is None or pd.isna(value) or str(value).strip() == "":
        return "<NA>"
    tokens = [
        tok
        for tok in re.sub(r"[^\w\s]", " ", str(value).lower()).split()
        if tok not in SUFFIXES
    ]
    return " ".join(tokens) or _norm_text(value)


def _norm_number(value: Any) -> str:
    if value is None or pd.isna(value) or str(value).strip() == "":
        return "<NA>"
    cleaned = re.sub(r"[^0-9.\-]", "", str(value))
    if cleaned in ("", "-", "."):
        return _norm_text(value)
    try:
        return f"{float(cleaned):.2f}"
    except ValueError:
        return _norm_text(value)


def normalize_record(row: dict[str, Any]) -> dict[str, str]:
    norm: dict[str, str] = {}
    for col in FORM_CONTENT_COLS:
        val = row.get(col, "")
        if DATE_RE.search(col):
            norm[col] = _parse_date(val)
        elif PARTY_RE.search(col):
            norm[col] = _norm_party(val)
        elif not ID_LIKE_RE.search(col) and col in (
            "total_value", "weight", "total_qty", "n_lines",
            "packing_total_weight", "transport_gross_weight",
            "declaration_gross_weight", "declaration_total_qty",
            "declaration_total_value", "instrument_value",
        ):
            norm[col] = _norm_number(val)
        else:
            norm[col] = _norm_text(val)
    return norm


def _token_set(norm: dict[str, str]) -> set[str]:
    return {f"{col}={norm[col]}" for col in FORM_CONTENT_COLS}


def _minhash(tokens: set[str]) -> MinHash:
    sig = MinHash(num_perm=NUM_PERM)
    for token in tokens:
        sig.update(token.encode("utf8"))
    return sig


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right)


def _classify(diff_cols: list[str], bank_changed: bool) -> tuple[str | None, str]:
    diff_set = set(diff_cols)
    if not diff_set:
        dtype = "other_bank_resubmission" if bank_changed else "exact_copy"
        return "exact", dtype
    near_type = next((k for k, g in NEAR_GROUPS.items() if diff_set <= g), "")
    if not near_type:
        if len(diff_set) <= MAX_OTHER_DIFF:
            near_type = "other_fields"
        else:
            return None, ""
    return "near", f"near_copy|{near_type}"


def _non_synthetic_ids(database_path: Path) -> set[str]:
    conn = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT s.submission_id
            FROM labels l
            JOIN invoices i ON i.invoice_id = l.invoice_id
            JOIN submissions s ON s.submission_id = i.submission_id
            WHERE l.is_synthetic = 0
            """
        ).fetchall()
    finally:
        conn.close()
    return {str(row[0]) for row in rows}


class DuplicateIndex:
    """In-memory MinHashLSH index built from real historical CSV rows."""

    def __init__(self, flat_csv_path: Path, database_path: Path):
        raw = pd.read_csv(flat_csv_path, dtype=str).fillna("")
        real_ids = _non_synthetic_ids(database_path)
        self.df = raw.loc[raw["submission_id"].isin(real_ids)].reset_index(drop=True)
        self.lsh = MinHashLSH(threshold=LSH_THRESHOLD, num_perm=NUM_PERM)
        self.records: dict[str, dict[str, Any]] = {}

        for row in self.df.to_dict(orient="records"):
            sid = str(row["submission_id"])
            norm = normalize_record(row)
            tokens = _token_set(norm)
            sig = _minhash(tokens)
            self.records[sid] = {
                "bank_id": str(row.get("submitted_bank_id", "")),
                "norm": norm,
                "tokens": tokens,
                "sig": sig,
            }
            self.lsh.insert(sid, sig)

    def check(
        self,
        flat_row: dict[str, Any],
        current_id: str,
        dashboard_candidates: list[dict[str, Any]],
        exclude_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        excluded = set(exclude_ids or set())
        excluded.add(current_id)

        query_norm = normalize_record(flat_row)
        query_tokens = _token_set(query_norm)
        query_sig = _minhash(query_tokens)
        query_bank = str(flat_row.get("submitted_bank_id", ""))

        # 1) Candidate lookup in historical CSV LSH index.
        best_id: str | None = None
        best_sim = 0.0
        best_bank = ""
        best_norm: dict[str, str] | None = None

        for cand_id in self.lsh.query(query_sig):
            if cand_id in excluded:
                continue
            cand = self.records[cand_id]
            sim = _jaccard(query_tokens, cand["tokens"])
            if sim > best_sim:
                best_id = cand_id
                best_sim = sim
                best_bank = cand["bank_id"]
                best_norm = cand["norm"]

        # 2) Direct check against non-rejected dashboard invoices.
        for item in dashboard_candidates:
            cand_id = str(item["submission_id"])
            if cand_id in excluded:
                continue
            cand_norm = normalize_record(item["flat_row"])
            cand_tokens = _token_set(cand_norm)
            sim = _jaccard(query_tokens, cand_tokens)
            if sim > best_sim:
                best_id = cand_id
                best_sim = sim
                best_bank = str(item["flat_row"].get("submitted_bank_id", ""))
                best_norm = cand_norm

        result = {
            "is_duplicate": False,
            "duplicate_match_id": None,
            "duplicate_similarity": round(float(best_sim), 4),
            "duplicate_type": "",
            "bank_changed": False,
            "diff_fields": "",
        }
        if best_id is not None and best_norm is not None and best_sim >= ACCEPT_THRESHOLD:
            diff_cols = [
                col for col in FORM_CONTENT_COLS if query_norm[col] != best_norm[col]
            ]
            bank_changed = query_bank != best_bank
            kind, dtype = _classify(diff_cols, bank_changed)
            if kind is not None:
                result.update(
                    {
                        "is_duplicate": True,
                        "duplicate_match_id": best_id,
                        "duplicate_type": dtype,
                        "bank_changed": bool(bank_changed),
                        "diff_fields": ";".join(diff_cols),
                    }
                )
        return result
