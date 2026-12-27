# """Python bridge to the TradeFinanceRegistry smart contract."""

# import hashlib
# import hmac
# import json
# import os
# from datetime import datetime, timezone
# from pathlib import Path
# from datetime import datetime, timezone
# from zoneinfo import ZoneInfo

# from dotenv import load_dotenv
# from web3 import Web3

# BASE_DIR = Path(__file__).resolve().parent
# load_dotenv(BASE_DIR / ".env")

# ARTIFACT_PATH = (
#     BASE_DIR / "artifacts" / "contracts"
#     / "TradeFinanceRegistry.sol" / "TradeFinanceRegistry.json"
# )

# STATUS = {0: "VERIFIED", 1: "FINANCED", 2: "REPAID", 3: "CANCELLED"}

# EVENTS = ("InvoiceRegistered", "InvoiceFinanced", "InvoiceRepaid", "InvoiceCancelled")

# # Older .env names still work
# KEY_ALIASES = {"BANK001": "BANK_A_PRIVATE_KEY", "BANK002": "BANK_B_PRIVATE_KEY"}


# def bank_private_key(bank_id):
#     key = os.getenv(f"{bank_id}_PRIVATE_KEY") or os.getenv(KEY_ALIASES.get(bank_id, ""))
#     if not key:
#         raise ValueError(f"No private key for {bank_id}: add {bank_id}_PRIVATE_KEY to .env")
#     return key


# def load_artifact():
#     if not ARTIFACT_PATH.exists():
#         raise FileNotFoundError("Compile the contract first: npx hardhat compile")
#     return json.loads(ARTIFACT_PATH.read_text())


# def _clean(value):
#     return " ".join(str(value or "").split()).upper()


# def generate_hash(invoice):
#     """Keyed fingerprint of seller + invoice number."""
#     secret = os.getenv("INVOICE_HASH_SECRET")
#     if not secret:
#         raise ValueError("INVOICE_HASH_SECRET missing in .env")

#     identity = [_clean(invoice.get("seller")), _clean(invoice.get("invoice_no"))]
#     if not all(identity):
#         raise ValueError("Seller and invoice number are required.")

#     message = json.dumps(identity, separators=(",", ":")).encode("utf-8")
#     return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()


# class BlockchainRegistry:

#     def __init__(self, private_key, w3=None, address=None):
#         if not private_key:
#             raise ValueError("Private key missing.")

#         self.w3 = w3 or Web3(Web3.HTTPProvider(os.getenv("RPC_URL") or "http://127.0.0.1:8545"))
#         if not self.w3.is_connected():
#             raise ConnectionError("Blockchain node is not running.")

#         address = address or os.getenv("CONTRACT_ADDRESS")
#         if not address:
#             raise ValueError("CONTRACT_ADDRESS missing in .env")
#         address = Web3.to_checksum_address(address)
#         if not self.w3.eth.get_code(address):
#             raise ValueError("No contract at CONTRACT_ADDRESS. Deploy again.")

#         self.account = self.w3.eth.account.from_key(private_key)
#         self.contract = self.w3.eth.contract(address=address, abi=load_artifact()["abi"])

#     def send_transaction(self, function):
#         transaction = function.build_transaction({
#             "from": self.account.address,
#             "nonce": self.w3.eth.get_transaction_count(self.account.address, "pending"),
#             "chainId": self.w3.eth.chain_id,
#             "gasPrice": self.w3.eth.gas_price,
#         })
#         signed = self.account.sign_transaction(transaction)
#         tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
#         receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
#         if receipt["status"] != 1:
#             raise RuntimeError("Transaction failed.")
#         return Web3.to_hex(tx_hash)

#     def authorize_bank(self, address):
#         return self.send_transaction(self.contract.functions.authorizeBank(address))

#     def revoke_bank(self, address):
#         return self.send_transaction(self.contract.functions.revokeBank(address))

#     def register_invoice(self, invoice_id, invoice_data, ai_status,
#                          duplicate_status, human_approval):
#         if ai_status != "PASSED":
#             raise ValueError("AI validation failed.")
#         if duplicate_status != "NOT_DUPLICATE":
#             raise ValueError("Duplicate invoice detected.")
#         if human_approval != "APPROVED":
#             raise ValueError("Human approval required.")

#         digest = generate_hash(invoice_data)
#         tx_hash = self.send_transaction(
#             self.contract.functions.registerInvoice(invoice_id, digest)
#         )
#         return {"invoice_id": invoice_id, "invoice_hash": "0x" + digest.hex(),
#                 "status": "VERIFIED", "transaction_hash": tx_hash}

#     def finance_invoice(self, invoice_id):
#         return self.send_transaction(self.contract.functions.financeInvoice(invoice_id))

#     def mark_repaid(self, invoice_id):
#         return self.send_transaction(self.contract.functions.markRepaid(invoice_id))

#     def cancel_invoice(self, invoice_id, reason):
#         return self.send_transaction(self.contract.functions.cancelInvoice(invoice_id, reason))

#     def get_invoice_status(self, invoice_id):
#         exists, status = self.contract.functions.checkInvoice(invoice_id).call()
#         if not exists:
#             return {"invoice_id": invoice_id, "exists": False, "status": "NOT_REGISTERED"}
#         record = self.contract.functions.getInvoice(invoice_id).call()
#         return {"invoice_id": invoice_id, "exists": True,
#                 "invoice_hash": "0x" + record[0].hex(),
#                 "registered_by": record[1], "financed_by": record[2],
#                 "status": STATUS[status]}

#     def history(self, invoice_id):
#         """Audit timeline of one invoice, built from contract events."""
#         rows = []
#         for name in EVENTS:
#             event = getattr(self.contract.events, name)
#             for log in event.get_logs(from_block=0):
#                 if log["args"]["invoiceId"] != invoice_id:
#                     continue
#                 block = self.w3.eth.get_block(log["blockNumber"])
#                 rows.append({
#                     "event": name.replace("Invoice", ""),
#                     # "time_utc": datetime.fromtimestamp(block["timestamp"], timezone.utc)
#                     #                     .strftime("%Y-%m-%d %H:%M:%S"),
#                     "time_pkt": datetime.fromtimestamp(
#     block.get("timestamp", 0),
#     tz=ZoneInfo("Asia/Karachi")
# ).strftime("%Y-%m-%d %H:%M:%S"),
#                     "bank": log["args"].get("bank", ""),
#                     "reason": log["args"].get("reason", ""),
#                     "block": log["blockNumber"],
#                     "transaction_hash": Web3.to_hex(log["transactionHash"]),
#                 })
#         return sorted(rows, key=lambda r: r["block"])


"""Python bridge to the TradeFinanceRegistry smart contract."""

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

ARTIFACT_PATH = (
    BASE_DIR / "artifacts" / "contracts"
    / "TradeFinanceRegistry.sol" / "TradeFinanceRegistry.json"
)

STATUS = {0: "VERIFIED", 1: "FINANCED", 2: "REPAID", 3: "CANCELLED"}

EVENTS = (
    "InvoiceRegistered",
    "InvoiceFinanced",
    "InvoiceRepaid",
    "InvoiceCancelled"
)

# Older .env names still work.
KEY_ALIASES = {
    "BANK001": "BANK_A_PRIVATE_KEY",
    "BANK002": "BANK_B_PRIVATE_KEY"
}


def bank_private_key(bank_id):
    key = (
        os.getenv(f"{bank_id}_PRIVATE_KEY")
        or os.getenv(KEY_ALIASES.get(bank_id, ""))
    )

    if not key:
        raise ValueError(
            f"No private key for {bank_id}: add {bank_id}_PRIVATE_KEY to .env"
        )

    return key


def load_artifact():
    if not ARTIFACT_PATH.exists():
        raise FileNotFoundError(
            "Compile the contract first: npx hardhat compile"
        )

    return json.loads(ARTIFACT_PATH.read_text())


def _clean(value):
    return " ".join(str(value or "").split()).upper()


def generate_hash(invoice):
    """Keyed fingerprint of seller + invoice number."""

    secret = os.getenv("INVOICE_HASH_SECRET")

    if not secret:
        raise ValueError("INVOICE_HASH_SECRET missing in .env")

    identity = [
        _clean(invoice.get("seller")),
        _clean(invoice.get("invoice_no"))
    ]

    if not all(identity):
        raise ValueError("Seller and invoice number are required.")

    message = json.dumps(
        identity,
        separators=(",", ":")
    ).encode("utf-8")

    return hmac.new(
        secret.encode("utf-8"),
        message,
        hashlib.sha256
    ).digest()


class BlockchainRegistry:

    # DOCKER CHANGE 1:
    # Added rpc_url so the application can explicitly select
    # the Besu Docker node RPC endpoint.
    def __init__(self, private_key, w3=None, address=None, rpc_url=None):

        if not private_key:
            raise ValueError("Private key missing.")

        # DOCKER CHANGE 2:
        # Connects Python to the Besu node running in Docker.
        # Uses the supplied rpc_url first, then RPC_URL from .env,
        # and finally the default local Besu RPC endpoint.
        # self.w3 = w3 or Web3(
        #     Web3.HTTPProvider(
        #         rpc_url or os.getenv("RPC_URL") or "http://127.0.0.1:8545"
        #     )
        # )
        self.w3 = w3 or Web3(
            Web3.HTTPProvider(
                rpc_url or os.getenv("RPC_URL") or "http://127.0.0.1:8545"
            )
        )

        if ExtraDataToPOAMiddleware not in self.w3.middleware_onion:
            self.w3.middleware_onion.inject(
                ExtraDataToPOAMiddleware,
                layer=0
            )

        if not self.w3.is_connected():
            raise ConnectionError("Blockchain node is not running.")

        address = address or os.getenv("CONTRACT_ADDRESS")

        if not address:
            raise ValueError("CONTRACT_ADDRESS missing in .env")

        address = Web3.to_checksum_address(address)

        if not self.w3.eth.get_code(address):
            raise ValueError(
                "No contract at CONTRACT_ADDRESS. Deploy again."
            )

        self.account = self.w3.eth.account.from_key(private_key)

        self.contract = self.w3.eth.contract(
            address=address,
            abi=load_artifact()["abi"]
        )

    def send_transaction(self, function):

        transaction = function.build_transaction({
            "from": self.account.address,
            "nonce": self.w3.eth.get_transaction_count(
                self.account.address,
                "pending"
            ),
            "chainId": self.w3.eth.chain_id,

            # DOCKER CHANGE 3:
            # Allows gas price to be configured through GAS_PRICE
            # in .env instead of relying only on the node's gas price.
            "gasPrice": int(
                os.getenv("GAS_PRICE", self.w3.eth.gas_price)
            ),
        })

        signed = self.account.sign_transaction(transaction)

        tx_hash = self.w3.eth.send_raw_transaction(
            signed.raw_transaction
        )

        receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)

        if receipt["status"] != 1:
            raise RuntimeError("Transaction failed.")

        return Web3.to_hex(tx_hash)

    def authorize_bank(self, address):
        return self.send_transaction(
            self.contract.functions.authorizeBank(address)
        )

    def revoke_bank(self, address):
        return self.send_transaction(
            self.contract.functions.revokeBank(address)
        )

    def register_invoice(
        self,
        invoice_id,
        invoice_data,
        ai_status,
        duplicate_status,
        human_approval
    ):

        if ai_status != "PASSED":
            raise ValueError("AI validation failed.")

        if duplicate_status != "NOT_DUPLICATE":
            raise ValueError("Duplicate invoice detected.")

        if human_approval != "APPROVED":
            raise ValueError("Human approval required.")

        digest = generate_hash(invoice_data)

        tx_hash = self.send_transaction(
            self.contract.functions.registerInvoice(
                invoice_id,
                digest
            )
        )

        return {
            "invoice_id": invoice_id,
            "invoice_hash": "0x" + digest.hex(),
            "status": "VERIFIED",
            "transaction_hash": tx_hash
        }

    def finance_invoice(self, invoice_id):
        return self.send_transaction(
            self.contract.functions.financeInvoice(invoice_id)
        )

    def mark_repaid(self, invoice_id):
        return self.send_transaction(
            self.contract.functions.markRepaid(invoice_id)
        )

    def cancel_invoice(self, invoice_id, reason):
        return self.send_transaction(
            self.contract.functions.cancelInvoice(invoice_id, reason)
        )

    def get_invoice_status(self, invoice_id):

        exists, status = (
            self.contract.functions.checkInvoice(invoice_id).call()
        )

        if not exists:
            return {
                "invoice_id": invoice_id,
                "exists": False,
                "status": "NOT_REGISTERED"
            }

        record = self.contract.functions.getInvoice(invoice_id).call()

        return {
            "invoice_id": invoice_id,
            "exists": True,
            "invoice_hash": "0x" + record[0].hex(),
            "registered_by": record[1],
            "financed_by": record[2],
            "status": STATUS[status]
        }

    # def history(self, invoice_id):
    #     """Audit timeline of one invoice, built from contract events."""

    #     rows = []

    #     for name in EVENTS:
    #         event = getattr(self.contract.events, name)

    #         for log in event.get_logs(from_block=0):

    #             if log["args"]["invoiceId"] != invoice_id:
    #                 continue

    #             block = self.w3.eth.get_block(log["blockNumber"])

    #             # Convert blockchain Unix timestamp into Pakistan Standard Time.
    #             # .get() safely handles a missing timestamp field.
    #             block_timestamp = block.get("timestamp")

    #             time_pkt = (
    #                 datetime.fromtimestamp(
    #                     block_timestamp,
    #                     tz=ZoneInfo("Asia/Karachi")
    #                 ).strftime("%Y-%m-%d %H:%M:%S")
    #                 if block_timestamp is not None
    #                 else "Timestamp unavailable"
    #             )

    #             rows.append({
    #                 "event": name.replace("Invoice", ""),
    #                 "time_pkt": time_pkt,
    #                 "bank": log["args"].get("bank", ""),
    #                 "reason": log["args"].get("reason", ""),
    #                 "block": log["blockNumber"],
    #                 "transaction_hash": Web3.to_hex(
    #                     log["transactionHash"]
    #                 ),
    #             })

    #     return sorted(rows, key=lambda r: r["block"])
    def history(self, invoice_id):
        """Audit timeline of one invoice, built from contract events."""
        rows = []
        latest = self.w3.eth.block_number
        for name in EVENTS:
            event = getattr(self.contract.events, name)
            # Besu limits one log query to 5000 blocks, so read in parts
            for start in range(0, latest + 1, 5000):
                end = min(start + 4999, latest)
                for log in event.get_logs(from_block=start, to_block=end):
                    if log["args"]["invoiceId"] != invoice_id:
                        continue
                    block = self.w3.eth.get_block(log["blockNumber"])
                    rows.append({
                        "event": name.replace("Invoice", ""),
                        # "time_utc": datetime.fromtimestamp(block["timestamp"], timezone.utc)
                        #                     .strftime("%Y-%m-%d %H:%M:%S"),
                        "time_utc": datetime.fromtimestamp(
    block.get("timestamp", 0), timezone.utc
).strftime("%Y-%m-%d %H:%M:%S"),
    #                    
                        "bank": log["args"].get("bank", ""),
                        "reason": log["args"].get("reason", ""),
                        "block": log["blockNumber"],
                        "transaction_hash": Web3.to_hex(log["transactionHash"]),
                    })
        return sorted(rows, key=lambda r: r["block"])