"""Authorize every bank listed in bank.csv. Safe to run again."""

import csv
import os
import sys
from pathlib import Path

from dotenv import set_key
from eth_account import Account

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import blockchain  # Also loads .env


def find_bank_csv():
    if len(sys.argv) > 1:
        return Path(sys.argv[1])

    for folder in (ROOT.parent / "data", ROOT / "data"):
        for name in ("bank.csv", "banks.csv"):
            hits = list(folder.rglob(name)) if folder.exists() else []
            if hits:
                return hits[0]

    raise FileNotFoundError(
        "bank.csv not found: give its path after the command"
    )


csv_path = find_bank_csv()
print("Reading banks from", csv_path)

with open(csv_path, newline="", encoding="utf-8-sig") as file:
    bank_ids = [
        row["bank_id"].strip()
        for row in csv.DictReader(file)
        if row["bank_id"].strip()
    ]

owner = blockchain.BlockchainRegistry(os.getenv("OWNER_PRIVATE_KEY"))
w3 = owner.w3

for bank_id in bank_ids:
    var = f"{bank_id}_PRIVATE_KEY"

    key = (
        os.getenv(var)
        or os.getenv(blockchain.KEY_ALIASES.get(bank_id, ""))
    )

    if not key:
        key = "0x" + Account.create().key.hex().removeprefix("0x")
        set_key(ROOT / ".env", var, key, quote_mode="never")
        os.environ[var] = key
        print("New wallet created for", bank_id)

    address = Account.from_key(key).address

    # DOCKER/BESU CHANGE:
    # Previously, every bank with a zero balance received 10 test ETH.
    # This is not required when Besu is configured with zero gas price.
    #
    # Previous condition (kept as a comment for reference):
    # if w3.eth.get_balance(address) == 0:

    # New condition:
    # Fund the bank only when GAS_PRICE is not "0" AND its balance is zero.
    # When GAS_PRICE=0, skip funding because transactions require no gas fee.
    if os.getenv("GAS_PRICE") != "0" and w3.eth.get_balance(address) == 0:

        funding = {
            "from": owner.account.address,
            "to": address,
            "value": w3.to_wei(10, "ether"),
            "nonce": w3.eth.get_transaction_count(
                owner.account.address,
                "pending"
            ),
            "chainId": w3.eth.chain_id,
            "gas": 21000,
            "gasPrice": w3.eth.gas_price,
        }

        signed = owner.account.sign_transaction(funding)

        w3.eth.wait_for_transaction_receipt(
            w3.eth.send_raw_transaction(signed.raw_transaction)
        )

        print("Funded", bank_id)

    if owner.contract.functions.authorizedBanks(address).call():
        print("Already authorized", bank_id, address)

    else:
        owner.authorize_bank(address)
        print("Authorized", bank_id, address)
