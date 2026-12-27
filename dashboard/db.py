# """Separate SQLite storage for the bank officer dashboard.

# Never modifies data/seed_0/master.sqlite3.
# """

# from __future__ import annotations

# from datetime import datetime, timezone
# import json
# from pathlib import Path
# import sqlite3
# from typing import Any

# ROOT = Path(__file__).resolve().parents[1]
# DASHBOARD_DB_PATH = ROOT / "dashboard_data" / "officer_dashboard.sqlite3"
# APPROVED_CSV_PATH = ROOT / "dashboard_data" / "approved_invoices.csv"
# REJECTED_CSV_PATH = ROOT / "dashboard_data" / "rejected_invoices.csv"

# DECISION_CSV_COLUMNS = [
#     "submission_id",
#     "bank_id",
#     "seller",
#     "buyer",
#     "amount",
#     "currency",
#     "invoice_date",
#     "predicted_label",
#     "probability",
#     "threshold",
#     "is_duplicate",
#     "duplicate_match_id",
#     "duplicate_similarity",
#     "duplicate_type",
#     "top_5_shap_reasons",
#     "decided_by_bank",
#     "decided_at",
# ]


# def _now_iso() -> str:
#     return datetime.now(timezone.utc).isoformat(timespec="seconds")


# def connect_db(db_path: Path = DASHBOARD_DB_PATH) -> sqlite3.Connection:
#     db_path.parent.mkdir(parents=True, exist_ok=True)
#     conn = sqlite3.connect(db_path)
#     conn.row_factory = sqlite3.Row
#     return conn


# def init_db(db_path: Path = DASHBOARD_DB_PATH) -> None:
#     conn = connect_db(db_path)
#     try:
#         conn.executescript(
#             """
#             CREATE TABLE IF NOT EXISTS invoices (
#                 submission_id TEXT PRIMARY KEY,
#                 bank_id TEXT NOT NULL,
#                 seller TEXT NOT NULL,
#                 buyer TEXT NOT NULL,
#                 amount TEXT NOT NULL,
#                 currency TEXT NOT NULL,
#                 invoice_date TEXT NOT NULL,
#                 status TEXT NOT NULL DEFAULT 'Pending',
#                 source_submission_id TEXT,
#                 exclude_self_from_dup INTEGER NOT NULL DEFAULT 0,
#                 flat_json TEXT NOT NULL,
#                 line_items_json TEXT NOT NULL,
#                 created_at TEXT NOT NULL,
#                 decided_by_bank TEXT,
#                 decided_at TEXT
#             );

#             CREATE TABLE IF NOT EXISTS validation_results (
#                 submission_id TEXT PRIMARY KEY,
#                 predicted_label TEXT NOT NULL,
#                 probability REAL NOT NULL,
#                 threshold REAL NOT NULL,
#                 is_duplicate INTEGER NOT NULL,
#                 duplicate_match_id TEXT,
#                 duplicate_similarity REAL NOT NULL,
#                 duplicate_type TEXT,
#                 bank_changed INTEGER NOT NULL,
#                 diff_fields TEXT,
#                 mismatches_json TEXT NOT NULL,
#                 shap_base_value REAL NOT NULL,
#                 shap_values_json TEXT NOT NULL,
#                 top_shap_json TEXT NOT NULL,
#                 features_json TEXT NOT NULL,
#                 validated_at TEXT NOT NULL,
#                 FOREIGN KEY (submission_id) REFERENCES invoices(submission_id)
#             );

#             CREATE TABLE IF NOT EXISTS approved_invoices (
#                 submission_id TEXT PRIMARY KEY,
#                 bank_id TEXT NOT NULL,
#                 seller TEXT NOT NULL,
#                 buyer TEXT NOT NULL,
#                 amount TEXT NOT NULL,
#                 currency TEXT NOT NULL,
#                 invoice_date TEXT NOT NULL,
#                 predicted_label TEXT,
#                 probability REAL,
#                 threshold REAL,
#                 is_duplicate INTEGER,
#                 duplicate_match_id TEXT,
#                 duplicate_similarity REAL,
#                 duplicate_type TEXT,
#                 top_5_shap_reasons TEXT,
#                 decided_by_bank TEXT NOT NULL,
#                 decided_at TEXT NOT NULL,
#                 flat_json TEXT NOT NULL,
#                 line_items_json TEXT NOT NULL
#             );

#             CREATE TABLE IF NOT EXISTS rejected_invoices (
#                 submission_id TEXT PRIMARY KEY,
#                 bank_id TEXT NOT NULL,
#                 seller TEXT NOT NULL,
#                 buyer TEXT NOT NULL,
#                 amount TEXT NOT NULL,
#                 currency TEXT NOT NULL,
#                 invoice_date TEXT NOT NULL,
#                 predicted_label TEXT,
#                 probability REAL,
#                 threshold REAL,
#                 is_duplicate INTEGER,
#                 duplicate_match_id TEXT,
#                 duplicate_similarity REAL,
#                 duplicate_type TEXT,
#                 top_5_shap_reasons TEXT,
#                 decided_by_bank TEXT NOT NULL,
#                 decided_at TEXT NOT NULL,
#                 flat_json TEXT NOT NULL,
#                 line_items_json TEXT NOT NULL
#             );
#             """
#         )
#         conn.commit()
#     finally:
#         conn.close()


# def next_submission_id(db_path: Path = DASHBOARD_DB_PATH) -> str:
#     init_db(db_path)
#     conn = connect_db(db_path)
#     try:
#         rows = conn.execute("SELECT submission_id FROM invoices").fetchall()
#     finally:
#         conn.close()
#     max_num = 0
#     for row in rows:
#         sid = str(row["submission_id"])
#         if sid.startswith("APP"):
#             suffix = sid[3:]
#             if suffix.isdigit():
#                 max_num = max(max_num, int(suffix))
#     return f"APP{max_num + 1:05d}"


# def add_invoice(
#     bank_id: str,
#     flat_row: dict[str, Any],
#     line_items: list[dict[str, Any]],
#     source_submission_id: str | None = None,
#     exclude_self_from_dup: bool = False,
#     db_path: Path = DASHBOARD_DB_PATH,
# ) -> str:
#     init_db(db_path)
#     submission_id = next_submission_id(db_path)
#     payload = dict(flat_row)
#     payload["submission_id"] = submission_id
#     payload["submitted_bank_id"] = bank_id

#     conn = connect_db(db_path)
#     try:
#         conn.execute(
#             """
#             INSERT INTO invoices (
#                 submission_id, bank_id, seller, buyer, amount, currency,
#                 invoice_date, status, source_submission_id,
#                 exclude_self_from_dup, flat_json, line_items_json, created_at
#             ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
#             """,
#             (
#                 submission_id,
#                 bank_id,
#                 str(payload.get("seller", "")),
#                 str(payload.get("buyer", "")),
#                 str(payload.get("total_value", "")),
#                 str(payload.get("currency", "")),
#                 str(payload.get("invoice_date", "")),
#                 "Pending",
#                 source_submission_id,
#                 1 if exclude_self_from_dup else 0,
#                 json.dumps(payload, ensure_ascii=False),
#                 json.dumps(line_items, ensure_ascii=False),
#                 _now_iso(),
#             ),
#         )
#         conn.commit()
#     finally:
#         conn.close()
#     return submission_id


# def list_invoices(
#     bank_id: str | None = None,
#     active_only: bool = False,
#     db_path: Path = DASHBOARD_DB_PATH,
# ) -> list[dict[str, Any]]:
#     init_db(db_path)
#     conn = connect_db(db_path)
#     try:
#         conditions = []
#         params: list[Any] = []
#         if bank_id:
#             conditions.append("i.bank_id = ?")
#             params.append(bank_id)
#         if active_only:
#             conditions.append("i.status IN ('Pending', 'Validated')")
#         where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
#         rows = conn.execute(
#             f"""
#             SELECT i.*, v.predicted_label, v.probability, v.threshold,
#                    v.is_duplicate, v.duplicate_match_id, v.duplicate_similarity,
#                    v.duplicate_type, v.bank_changed, v.diff_fields,
#                    v.mismatches_json, v.shap_base_value, v.shap_values_json,
#                    v.top_shap_json, v.features_json, v.validated_at
#             FROM invoices i
#             LEFT JOIN validation_results v ON v.submission_id = i.submission_id
#             {where_clause}
#             ORDER BY i.created_at DESC, i.submission_id DESC
#             """,
#             tuple(params),
#         ).fetchall()
#     finally:
#         conn.close()
#     return [dict(row) for row in rows]


# def get_invoice(
#     submission_id: str, db_path: Path = DASHBOARD_DB_PATH
# ) -> dict[str, Any] | None:
#     init_db(db_path)
#     conn = connect_db(db_path)
#     try:
#         row = conn.execute(
#             """
#             SELECT i.*, v.predicted_label, v.probability, v.threshold,
#                    v.is_duplicate, v.duplicate_match_id, v.duplicate_similarity,
#                    v.duplicate_type, v.bank_changed, v.diff_fields,
#                    v.mismatches_json, v.shap_base_value, v.shap_values_json,
#                    v.top_shap_json, v.features_json, v.validated_at
#             FROM invoices i
#             LEFT JOIN validation_results v ON v.submission_id = i.submission_id
#             WHERE i.submission_id = ?
#             """,
#             (submission_id,),
#         ).fetchone()
#     finally:
#         conn.close()
#     return dict(row) if row is not None else None


# def save_validation_result(
#     submission_id: str,
#     result: dict[str, Any],
#     db_path: Path = DASHBOARD_DB_PATH,
# ) -> None:
#     init_db(db_path)
#     conn = connect_db(db_path)
#     try:
#         conn.execute(
#             """
#             INSERT INTO validation_results (
#                 submission_id, predicted_label, probability, threshold,
#                 is_duplicate, duplicate_match_id, duplicate_similarity,
#                 duplicate_type, bank_changed, diff_fields, mismatches_json,
#                 shap_base_value, shap_values_json, top_shap_json,
#                 features_json, validated_at
#             ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
#             ON CONFLICT(submission_id) DO UPDATE SET
#                 predicted_label = excluded.predicted_label,
#                 probability = excluded.probability,
#                 threshold = excluded.threshold,
#                 is_duplicate = excluded.is_duplicate,
#                 duplicate_match_id = excluded.duplicate_match_id,
#                 duplicate_similarity = excluded.duplicate_similarity,
#                 duplicate_type = excluded.duplicate_type,
#                 bank_changed = excluded.bank_changed,
#                 diff_fields = excluded.diff_fields,
#                 mismatches_json = excluded.mismatches_json,
#                 shap_base_value = excluded.shap_base_value,
#                 shap_values_json = excluded.shap_values_json,
#                 top_shap_json = excluded.top_shap_json,
#                 features_json = excluded.features_json,
#                 validated_at = excluded.validated_at
#             """,
#             (
#                 submission_id,
#                 result["predicted_label"],
#                 float(result["probability"]),
#                 float(result["threshold"]),
#                 1 if result["is_duplicate"] else 0,
#                 result.get("duplicate_match_id"),
#                 float(result.get("duplicate_similarity", 0.0)),
#                 result.get("duplicate_type", ""),
#                 1 if result.get("bank_changed") else 0,
#                 result.get("diff_fields", ""),
#                 json.dumps(result["mismatches"], ensure_ascii=False),
#                 float(result["shap_base_value"]),
#                 json.dumps(result["shap_values"], ensure_ascii=False),
#                 json.dumps(result["top_shap"], ensure_ascii=False),
#                 json.dumps(result["features"], ensure_ascii=False),
#                 _now_iso(),
#             ),
#         )
#         # Move Pending -> Validated; keep Approved/Rejected if officer decides again later.
#         conn.execute(
#             """
#             UPDATE invoices
#             SET status = 'Validated'
#             WHERE submission_id = ? AND status = 'Pending'
#             """,
#             (submission_id,),
#         )
#         conn.commit()
#     finally:
#         conn.close()


# def _format_shap_reasons(top_shap_json: str | None) -> str:
#     if not top_shap_json:
#         return ""
#     items = json.loads(top_shap_json)
#     return "; ".join(
#         f"{x['feature']}={x['value']} ({x['shap_value']:+.3f} {x['effect']})"
#         for x in items
#     )


# def _export_decision_csv(conn: sqlite3.Connection, table: str, csv_path: Path) -> None:
#     import csv

#     cols = ", ".join(DECISION_CSV_COLUMNS)
#     rows = conn.execute(
#         f"SELECT {cols} FROM {table} ORDER BY decided_at DESC, submission_id DESC"
#     ).fetchall()
#     csv_path.parent.mkdir(parents=True, exist_ok=True)
#     with csv_path.open("w", encoding="utf-8", newline="") as handle:
#         writer = csv.DictWriter(handle, fieldnames=DECISION_CSV_COLUMNS)
#         writer.writeheader()
#         for row in rows:
#             writer.writerow(dict(row))


# def set_officer_decision(
#     submission_id: str,
#     decision: str,
#     bank_id: str,
#     db_path: Path = DASHBOARD_DB_PATH,
# ) -> None:
#     if decision not in ("Approved", "Rejected"):
#         raise ValueError(f"Unsupported decision: {decision}")
#     init_db(db_path)
#     decided_at = _now_iso()
#     conn = connect_db(db_path)
#     try:
#         conn.execute(
#             """
#             UPDATE invoices
#             SET status = ?, decided_by_bank = ?, decided_at = ?
#             WHERE submission_id = ?
#             """,
#             (decision, bank_id, decided_at, submission_id),
#         )
#         rec = conn.execute(
#             """
#             SELECT i.*, v.predicted_label, v.probability, v.threshold,
#                    v.is_duplicate, v.duplicate_match_id, v.duplicate_similarity,
#                    v.duplicate_type, v.top_shap_json
#             FROM invoices i
#             LEFT JOIN validation_results v ON v.submission_id = i.submission_id
#             WHERE i.submission_id = ?
#             """,
#             (submission_id,),
#         ).fetchone()
#         if rec is not None:
#             target_table = "approved_invoices" if decision == "Approved" else "rejected_invoices"
#             other_table = "rejected_invoices" if decision == "Approved" else "approved_invoices"
#             csv_path = APPROVED_CSV_PATH if decision == "Approved" else REJECTED_CSV_PATH
#             other_csv = REJECTED_CSV_PATH if decision == "Approved" else APPROVED_CSV_PATH

#             conn.execute(f"DELETE FROM {other_table} WHERE submission_id = ?", (submission_id,))
#             conn.execute(
#                 f"""
#                 INSERT INTO {target_table} (
#                     submission_id, bank_id, seller, buyer, amount, currency,
#                     invoice_date, predicted_label, probability, threshold,
#                     is_duplicate, duplicate_match_id, duplicate_similarity,
#                     duplicate_type, top_5_shap_reasons, decided_by_bank,
#                     decided_at, flat_json, line_items_json
#                 ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
#                 ON CONFLICT(submission_id) DO UPDATE SET
#                     predicted_label = excluded.predicted_label,
#                     probability = excluded.probability,
#                     threshold = excluded.threshold,
#                     is_duplicate = excluded.is_duplicate,
#                     duplicate_match_id = excluded.duplicate_match_id,
#                     duplicate_similarity = excluded.duplicate_similarity,
#                     duplicate_type = excluded.duplicate_type,
#                     top_5_shap_reasons = excluded.top_5_shap_reasons,
#                     decided_by_bank = excluded.decided_by_bank,
#                     decided_at = excluded.decided_at
#                 """,
#                 (
#                     rec["submission_id"],
#                     rec["bank_id"],
#                     rec["seller"],
#                     rec["buyer"],
#                     rec["amount"],
#                     rec["currency"],
#                     rec["invoice_date"],
#                     rec["predicted_label"],
#                     rec["probability"],
#                     rec["threshold"],
#                     rec["is_duplicate"],
#                     rec["duplicate_match_id"],
#                     rec["duplicate_similarity"],
#                     rec["duplicate_type"],
#                     _format_shap_reasons(rec["top_shap_json"]),
#                     bank_id,
#                     decided_at,
#                     rec["flat_json"],
#                     rec["line_items_json"],
#                 ),
#             )
#             conn.commit()
#             _export_decision_csv(conn, target_table, csv_path)
#             _export_decision_csv(conn, other_table, other_csv)
#         else:
#             conn.commit()
#     finally:
#         conn.close()

"""Separate SQLite storage for the bank officer dashboard.

Never modifies data/seed_0/master.sqlite3.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DB_PATH = ROOT / "dashboard_data" / "officer_dashboard.sqlite3"
APPROVED_CSV_PATH = ROOT / "dashboard_data" / "approved_invoices.csv"
REJECTED_CSV_PATH = ROOT / "dashboard_data" / "rejected_invoices.csv"

DECISION_CSV_COLUMNS = [
    "submission_id",
    "bank_id",
    "seller",
    "buyer",
    "amount",
    "currency",
    "invoice_date",
    "predicted_label",
    "probability",
    "threshold",
    "is_duplicate",
    "duplicate_match_id",
    "duplicate_similarity",
    "duplicate_type",
    "top_5_shap_reasons",
    "decided_by_bank",
    "decided_at",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_db(db_path: Path = DASHBOARD_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DASHBOARD_DB_PATH) -> None:
    conn = connect_db(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                submission_id TEXT PRIMARY KEY,
                bank_id TEXT NOT NULL,
                seller TEXT NOT NULL,
                buyer TEXT NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                invoice_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                source_submission_id TEXT,
                exclude_self_from_dup INTEGER NOT NULL DEFAULT 0,
                flat_json TEXT NOT NULL,
                line_items_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                decided_by_bank TEXT,
                decided_at TEXT
            );

            CREATE TABLE IF NOT EXISTS validation_results (
                submission_id TEXT PRIMARY KEY,
                predicted_label TEXT NOT NULL,
                probability REAL NOT NULL,
                threshold REAL NOT NULL,
                is_duplicate INTEGER NOT NULL,
                duplicate_match_id TEXT,
                duplicate_similarity REAL NOT NULL,
                duplicate_type TEXT,
                bank_changed INTEGER NOT NULL,
                diff_fields TEXT,
                mismatches_json TEXT NOT NULL,
                shap_base_value REAL NOT NULL,
                shap_values_json TEXT NOT NULL,
                top_shap_json TEXT NOT NULL,
                features_json TEXT NOT NULL,
                validated_at TEXT NOT NULL,
                FOREIGN KEY (submission_id) REFERENCES invoices(submission_id)
            );

            CREATE TABLE IF NOT EXISTS approved_invoices (
                submission_id TEXT PRIMARY KEY,
                bank_id TEXT NOT NULL,
                seller TEXT NOT NULL,
                buyer TEXT NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                invoice_date TEXT NOT NULL,
                predicted_label TEXT,
                probability REAL,
                threshold REAL,
                is_duplicate INTEGER,
                duplicate_match_id TEXT,
                duplicate_similarity REAL,
                duplicate_type TEXT,
                top_5_shap_reasons TEXT,
                decided_by_bank TEXT NOT NULL,
                decided_at TEXT NOT NULL,
                flat_json TEXT NOT NULL,
                line_items_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rejected_invoices (
                submission_id TEXT PRIMARY KEY,
                bank_id TEXT NOT NULL,
                seller TEXT NOT NULL,
                buyer TEXT NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                invoice_date TEXT NOT NULL,
                predicted_label TEXT,
                probability REAL,
                threshold REAL,
                is_duplicate INTEGER,
                duplicate_match_id TEXT,
                duplicate_similarity REAL,
                duplicate_type TEXT,
                top_5_shap_reasons TEXT,
                decided_by_bank TEXT NOT NULL,
                decided_at TEXT NOT NULL,
                flat_json TEXT NOT NULL,
                line_items_json TEXT NOT NULL
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def next_submission_id(db_path: Path = DASHBOARD_DB_PATH) -> str:
    init_db(db_path)
    conn = connect_db(db_path)
    try:
        rows = conn.execute("SELECT submission_id FROM invoices").fetchall()
    finally:
        conn.close()
    max_num = 0
    for row in rows:
        sid = str(row["submission_id"])
        if sid.startswith("APP"):
            suffix = sid[3:]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"APP{max_num + 1:05d}"


def add_invoice(
    bank_id: str,
    flat_row: dict[str, Any],
    line_items: list[dict[str, Any]],
    source_submission_id: str | None = None,
    exclude_self_from_dup: bool = False,
    db_path: Path = DASHBOARD_DB_PATH,
) -> str:
    init_db(db_path)
    submission_id = next_submission_id(db_path)
    payload = dict(flat_row)
    payload["submission_id"] = submission_id
    payload["submitted_bank_id"] = bank_id

    conn = connect_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO invoices (
                submission_id, bank_id, seller, buyer, amount, currency,
                invoice_date, status, source_submission_id,
                exclude_self_from_dup, flat_json, line_items_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                submission_id,
                bank_id,
                str(payload.get("seller", "")),
                str(payload.get("buyer", "")),
                str(payload.get("total_value", "")),
                str(payload.get("currency", "")),
                str(payload.get("invoice_date", "")),
                "Pending",
                source_submission_id,
                1 if exclude_self_from_dup else 0,
                json.dumps(payload, ensure_ascii=False),
                json.dumps(line_items, ensure_ascii=False),
                _now_iso(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return submission_id


def list_invoices(
    bank_id: str | None = None,
    active_only: bool = False,
    db_path: Path = DASHBOARD_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    conn = connect_db(db_path)
    try:
        conditions = []
        params: list[Any] = []
        if bank_id:
            conditions.append("i.bank_id = ?")
            params.append(bank_id)
        if active_only:
            conditions.append("i.status IN ('Pending', 'Validated')")
        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        rows = conn.execute(
            f"""
            SELECT i.*, v.predicted_label, v.probability, v.threshold,
                   v.is_duplicate, v.duplicate_match_id, v.duplicate_similarity,
                   v.duplicate_type, v.bank_changed, v.diff_fields,
                   v.mismatches_json, v.shap_base_value, v.shap_values_json,
                   v.top_shap_json, v.features_json, v.validated_at
            FROM invoices i
            LEFT JOIN validation_results v ON v.submission_id = i.submission_id
            {where_clause}
            ORDER BY i.created_at DESC, i.submission_id DESC
            """,
            tuple(params),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def get_invoice(
    submission_id: str, db_path: Path = DASHBOARD_DB_PATH
) -> dict[str, Any] | None:
    init_db(db_path)
    conn = connect_db(db_path)
    try:
        row = conn.execute(
            """
            SELECT i.*, v.predicted_label, v.probability, v.threshold,
                   v.is_duplicate, v.duplicate_match_id, v.duplicate_similarity,
                   v.duplicate_type, v.bank_changed, v.diff_fields,
                   v.mismatches_json, v.shap_base_value, v.shap_values_json,
                   v.top_shap_json, v.features_json, v.validated_at
            FROM invoices i
            LEFT JOIN validation_results v ON v.submission_id = i.submission_id
            WHERE i.submission_id = ?
            """,
            (submission_id,),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row is not None else None


def save_validation_result(
    submission_id: str,
    result: dict[str, Any],
    db_path: Path = DASHBOARD_DB_PATH,
) -> None:
    init_db(db_path)
    conn = connect_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO validation_results (
                submission_id, predicted_label, probability, threshold,
                is_duplicate, duplicate_match_id, duplicate_similarity,
                duplicate_type, bank_changed, diff_fields, mismatches_json,
                shap_base_value, shap_values_json, top_shap_json,
                features_json, validated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(submission_id) DO UPDATE SET
                predicted_label = excluded.predicted_label,
                probability = excluded.probability,
                threshold = excluded.threshold,
                is_duplicate = excluded.is_duplicate,
                duplicate_match_id = excluded.duplicate_match_id,
                duplicate_similarity = excluded.duplicate_similarity,
                duplicate_type = excluded.duplicate_type,
                bank_changed = excluded.bank_changed,
                diff_fields = excluded.diff_fields,
                mismatches_json = excluded.mismatches_json,
                shap_base_value = excluded.shap_base_value,
                shap_values_json = excluded.shap_values_json,
                top_shap_json = excluded.top_shap_json,
                features_json = excluded.features_json,
                validated_at = excluded.validated_at
            """,
            (
                submission_id,
                result["predicted_label"],
                float(result["probability"]),
                float(result["threshold"]),
                1 if result["is_duplicate"] else 0,
                result.get("duplicate_match_id"),
                float(result.get("duplicate_similarity", 0.0)),
                result.get("duplicate_type", ""),
                1 if result.get("bank_changed") else 0,
                result.get("diff_fields", ""),
                json.dumps(result["mismatches"], ensure_ascii=False),
                float(result["shap_base_value"]),
                json.dumps(result["shap_values"], ensure_ascii=False),
                json.dumps(result["top_shap"], ensure_ascii=False),
                json.dumps(result["features"], ensure_ascii=False),
                _now_iso(),
            ),
        )
        # Move Pending -> Validated; keep Approved/Rejected if officer decides again later.
        conn.execute(
            """
            UPDATE invoices
            SET status = 'Validated'
            WHERE submission_id = ? AND status = 'Pending'
            """,
            (submission_id,),
        )
        conn.commit()
    finally:
        conn.close()


def _format_shap_reasons(top_shap_json: str | None) -> str:
    if not top_shap_json:
        return ""
    items = json.loads(top_shap_json)
    return "; ".join(
        f"{x['feature']}={x['value']} ({x['shap_value']:+.3f} {x['effect']})"
        for x in items
    )


def _export_decision_csv(conn: sqlite3.Connection, table: str, csv_path: Path) -> None:
    import csv

    cols = ", ".join(DECISION_CSV_COLUMNS)
    rows = conn.execute(
        f"SELECT {cols} FROM {table} ORDER BY decided_at DESC, submission_id DESC"
    ).fetchall()
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DECISION_CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row))


def set_officer_decision(
    submission_id: str,
    decision: str,
    bank_id: str,
    db_path: Path = DASHBOARD_DB_PATH,
) -> None:
    if decision not in ("Approved", "Rejected"):
        raise ValueError(f"Unsupported decision: {decision}")
    init_db(db_path)
    decided_at = _now_iso()
    conn = connect_db(db_path)
    try:
        conn.execute(
            """
            UPDATE invoices
            SET status = ?, decided_by_bank = ?, decided_at = ?
            WHERE submission_id = ?
            """,
            (decision, bank_id, decided_at, submission_id),
        )
        rec = conn.execute(
            """
            SELECT i.*, v.predicted_label, v.probability, v.threshold,
                   v.is_duplicate, v.duplicate_match_id, v.duplicate_similarity,
                   v.duplicate_type, v.top_shap_json
            FROM invoices i
            LEFT JOIN validation_results v ON v.submission_id = i.submission_id
            WHERE i.submission_id = ?
            """,
            (submission_id,),
        ).fetchone()
        if rec is not None:
            target_table = "approved_invoices" if decision == "Approved" else "rejected_invoices"
            other_table = "rejected_invoices" if decision == "Approved" else "approved_invoices"
            csv_path = APPROVED_CSV_PATH if decision == "Approved" else REJECTED_CSV_PATH
            other_csv = REJECTED_CSV_PATH if decision == "Approved" else APPROVED_CSV_PATH

            conn.execute(f"DELETE FROM {other_table} WHERE submission_id = ?", (submission_id,))
            conn.execute(
                f"""
                INSERT INTO {target_table} (
                    submission_id, bank_id, seller, buyer, amount, currency,
                    invoice_date, predicted_label, probability, threshold,
                    is_duplicate, duplicate_match_id, duplicate_similarity,
                    duplicate_type, top_5_shap_reasons, decided_by_bank,
                    decided_at, flat_json, line_items_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(submission_id) DO UPDATE SET
                    predicted_label = excluded.predicted_label,
                    probability = excluded.probability,
                    threshold = excluded.threshold,
                    is_duplicate = excluded.is_duplicate,
                    duplicate_match_id = excluded.duplicate_match_id,
                    duplicate_similarity = excluded.duplicate_similarity,
                    duplicate_type = excluded.duplicate_type,
                    top_5_shap_reasons = excluded.top_5_shap_reasons,
                    decided_by_bank = excluded.decided_by_bank,
                    decided_at = excluded.decided_at
                """,
                (
                    rec["submission_id"],
                    rec["bank_id"],
                    rec["seller"],
                    rec["buyer"],
                    rec["amount"],
                    rec["currency"],
                    rec["invoice_date"],
                    rec["predicted_label"],
                    rec["probability"],
                    rec["threshold"],
                    rec["is_duplicate"],
                    rec["duplicate_match_id"],
                    rec["duplicate_similarity"],
                    rec["duplicate_type"],
                    _format_shap_reasons(rec["top_shap_json"]),
                    bank_id,
                    decided_at,
                    rec["flat_json"],
                    rec["line_items_json"],
                ),
            )
            conn.commit()
            _export_decision_csv(conn, target_table, csv_path)
            _export_decision_csv(conn, other_table, other_csv)
        else:
            conn.commit()
    finally:
        conn.close()

    # Send the decision to the blockchain. Failures are recorded, not raised.
    from dashboard.blockchain_bridge import sync_decision

    sync_decision(submission_id, db_path)