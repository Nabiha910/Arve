"""Register approved invoices and write blockchain_log.csv."""
import csv
import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from dashboard import db
from dashboard.blockchain_bridge import get_record, sync_all
from web3 import Web3  # the bridge import above also sets up the Blockchain path
import blockchain  # loads .env

sync_all()

w3 = Web3(Web3.HTTPProvider(os.getenv("RPC_URL") or "http://127.0.0.1:8545"))
log_path = PROJECT / "dashboard_data" / "blockchain_log.csv"

with open(log_path, "w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)
    writer.writerow(["submission_id", "bank_id", "state", "invoice_fingerprint",
                     "transaction_hash", "block_number", "block_hash", "message"])

    for invoice in reversed(db.list_invoices()):
        if invoice["status"] != "Approved":
            continue
        record = get_record(invoice["submission_id"]) or {}
        block_number = block_hash = ""
        if record.get("state") == "REGISTERED" and record.get("transaction_hash"):
            try:
                receipt = w3.eth.get_transaction_receipt(record["transaction_hash"])
                block_number = receipt["blockNumber"]
                block_hash = Web3.to_hex(receipt["blockHash"])
            except Exception:
                pass
        writer.writerow([invoice["submission_id"], invoice["decided_by_bank"],
                         record.get("state", "NOT SENT"), record.get("invoice_hash"),
                         record.get("transaction_hash"), block_number, block_hash,
                         record.get("message")])

print("Log saved:", log_path)