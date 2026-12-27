"""Sends officer decisions to the blockchain (backend only)."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
import os

from dashboard import db

sys.path.insert(0, str(db.ROOT / "Blockchain"))


# def registry_for(bank_id: str):
#     from blockchain import BlockchainRegistry, bank_private_key
#     return BlockchainRegistry(bank_private_key(bank_id))
# def registry_for(bank_id: str):
#     from blockchain import BlockchainRegistry, bank_private_key
#     return BlockchainRegistry(
#         bank_private_key(bank_id),
#         rpc_url=os.getenv(f"{bank_id}_RPC_URL"),
#     )
def chain_banks() -> list[str]:
    """Banks that are allowed to write to the chain."""
    raw = os.getenv("ALLOWED_CHAIN_BANKS", "BANK001,BANK002")
    return [b.strip() for b in raw.split(",") if b.strip()]


def registry_for(bank_id: str):
    """Connect a bank to its own node. No fallback to another node."""
    from blockchain import BlockchainRegistry, bank_private_key

    if bank_id not in chain_banks():
        raise ValueError(
            f"{bank_id} has no node. Only {', '.join(chain_banks())} can write to the chain."
        )

    rpc = os.getenv(f"{bank_id}_RPC_URL")
    if not rpc:
        raise ValueError(f"{bank_id}_RPC_URL is missing in .env")

    return BlockchainRegistry(bank_private_key(bank_id), rpc_url=rpc)


def chain_status(submission_id: str, bank_id: str) -> dict:
    """Read the live status from the chain.
    Returns VERIFIED, FINANCED, REPAID, CANCELLED or NOT_REGISTERED.
    If the node cannot be reached it returns UNAVAILABLE."""
    try:
        return registry_for(bank_id).get_invoice_status(submission_id)
    except Exception as error:
        return {"exists": False, "status": "UNAVAILABLE", "error": str(error)}


def finance(submission_id: str, bank_id: str):
    """Finance a VERIFIED invoice on the chain."""
    try:
        tx = registry_for(bank_id).finance_invoice(submission_id)
        return _save(db.DASHBOARD_DB_PATH, submission_id, "FINANCED", tx_hash=tx)
    except Exception as error:
        return _save(db.DASHBOARD_DB_PATH, submission_id, "FAILED", str(error))


def repay(submission_id: str, bank_id: str):
    """Mark a FINANCED invoice as repaid on the chain."""
    try:
        tx = registry_for(bank_id).mark_repaid(submission_id)
        return _save(db.DASHBOARD_DB_PATH, submission_id, "REPAID", tx_hash=tx)
    except Exception as error:
        return _save(db.DASHBOARD_DB_PATH, submission_id, "FAILED", str(error))

def _connect(db_path: Path):
    conn = db.connect_db(db_path)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS blockchain_records (
               submission_id TEXT PRIMARY KEY, state TEXT NOT NULL, message TEXT,
               invoice_hash TEXT, transaction_hash TEXT, updated_at TEXT NOT NULL)"""
    )
    return conn


def get_record(submission_id: str, db_path: Path = db.DASHBOARD_DB_PATH) -> dict | None:
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM blockchain_records WHERE submission_id = ?", (submission_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _save(db_path, submission_id, state, message="", invoice_hash=None, tx_hash=None):
    conn = _connect(db_path)
    try:
        conn.execute(
            """INSERT INTO blockchain_records VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(submission_id) DO UPDATE SET
                   state = excluded.state, message = excluded.message,
                   invoice_hash = COALESCE(excluded.invoice_hash, invoice_hash),
                   transaction_hash = COALESCE(excluded.transaction_hash, transaction_hash),
                   updated_at = excluded.updated_at""",
            (submission_id, state, message, invoice_hash, tx_hash,
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        conn.commit()
    finally:
        conn.close()
    print("Blockchain:", submission_id, state, message)
    return submission_id, state, message


def sync_decision(submission_id: str, db_path: Path = db.DASHBOARD_DB_PATH):
    """Make the chain match the officer's decision."""
    try:
        invoice = db.get_invoice(submission_id, db_path)
        if invoice is None:
            return submission_id, "SKIPPED", "Unknown invoice"
        bank_id = invoice["decided_by_bank"]

        if invoice["status"] == "Rejected":
            record = get_record(submission_id, db_path)
            if not record or not record["transaction_hash"]:
                return submission_id, "SKIPPED", "Rejected, never registered"
            registry = registry_for(bank_id)
            tx = None
            if registry.get_invoice_status(submission_id)["status"] != "CANCELLED":
                tx = registry.cancel_invoice(submission_id, "Rejected by officer")
            return _save(db_path, submission_id, "CANCELLED", tx_hash=tx)

        if invoice["status"] != "Approved":
            return submission_id, "SKIPPED", "Not approved yet"
        if invoice["predicted_label"] != "not_altered" or invoice["is_duplicate"] != 0:
            return _save(db_path, submission_id, "BLOCKED",
                         "AI check missing, flagged as altered, or duplicate")

        from blockchain import generate_hash
        data = json.loads(invoice["flat_json"])
        registry = registry_for(bank_id)
        current = registry.get_invoice_status(submission_id)
        if current["exists"] and current["status"] != "CANCELLED":
            if current["invoice_hash"] != "0x" + generate_hash(data).hex():
                return _save(db_path, submission_id, "FAILED",
                             "This ID is on chain for a different invoice")
            return _save(db_path, submission_id, "REGISTERED", "Already on chain",
                         current["invoice_hash"])
        result = registry.register_invoice(
            submission_id, data, "PASSED", "NOT_DUPLICATE", "APPROVED"
        )
        return _save(db_path, submission_id, "REGISTERED", "",
                     result["invoice_hash"], result["transaction_hash"])
    except Exception as error:
        return _save(db_path, submission_id, "FAILED", str(error))


def sync_all(db_path: Path = db.DASHBOARD_DB_PATH):
    return [
        sync_decision(row["submission_id"], db_path)
        for row in reversed(db.list_invoices(db_path=db_path))
        if row["status"] in ("Approved", "Rejected")
    ]