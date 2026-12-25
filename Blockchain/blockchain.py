
import os
import json
import hashlib

from pathlib import Path
from web3 import Web3
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

RPC_URL = os.getenv(
    "RPC_URL",
    "http://127.0.0.1:8545"
)

ARTIFACT_PATH = (
    BASE_DIR
    / "artifacts"
    / "contracts"
    / "TradeFinanceRegistry.sol"
    / "TradeFinanceRegistry.json"
)

STATUS = {
    0: "VERIFIED",
    1: "FINANCED",
    2: "REPAID"
}


class BlockchainRegistry:

    def __init__(self, private_key):

        if not private_key:
            raise ValueError("Private key missing.")

        self.w3 = Web3(
            Web3.HTTPProvider(RPC_URL)
        )

        if not self.w3.is_connected():
            raise ConnectionError(
                "Hardhat blockchain is not running."
            )

        if not ARTIFACT_PATH.exists():
            raise FileNotFoundError(
                "Compile the Solidity contract first."
            )

        with open(ARTIFACT_PATH, "r") as file:
            artifact = json.load(file)

        self.account = self.w3.eth.account.from_key(
            private_key
        )

        address = os.getenv("CONTRACT_ADDRESS")

        if not address:
            raise ValueError(
                "CONTRACT_ADDRESS missing in .env"
            )

        self.contract = self.w3.eth.contract(
            address=Web3.to_checksum_address(address),
            abi=artifact["abi"]
        )

    # Send signed transaction
    def send_transaction(self, function):

        nonce = self.w3.eth.get_transaction_count(
            self.account.address,
            "pending"
        )

        transaction = function.build_transaction({

            "from": self.account.address,

            "nonce": nonce,

            "chainId": self.w3.eth.chain_id,

            "gas": 700000,

            "gasPrice": self.w3.eth.gas_price

        })

        signed = self.account.sign_transaction(
            transaction
        )

        tx_hash = self.w3.eth.send_raw_transaction(
            signed.raw_transaction
        )

        receipt = self.w3.eth.wait_for_transaction_receipt(
            tx_hash
        )

        if receipt["status"] != 1:
            raise RuntimeError("Transaction failed.")

        return self.w3.to_hex(tx_hash)

    # Generate SHA-256 invoice fingerprint
    @staticmethod
    def generate_hash(invoice_data):

        invoice_json = json.dumps(
            invoice_data,
            sort_keys=True,
            separators=(",", ":"),
            default=str
        )

        digest = hashlib.sha256(
            invoice_json.encode("utf-8")
        ).digest()

        return digest

    # Authorize a bank
    def authorize_bank(self, bank_address):

        function = self.contract.functions.authorizeBank(
            Web3.to_checksum_address(bank_address)
        )

        return self.send_transaction(function)

    # Register invoice after all checks
    def register_invoice(
        self,
        invoice_id,
        invoice_data,
        ai_status,
        duplicate_status,
        human_approval
    ):

        if ai_status != "PASSED":
            raise ValueError(
                "AI validation failed."
            )

        if duplicate_status != "NOT_DUPLICATE":
            raise ValueError(
                "Duplicate invoice detected."
            )

        if human_approval != "APPROVED":
            raise ValueError(
                "Human approval required."
            )

        exists, status = (
            self.contract.functions.checkInvoice(
                invoice_id
            ).call()
        )

        if exists:
            raise ValueError(
                "Invoice already registered."
            )

        digest = self.generate_hash(invoice_data)

        already_used = (
            self.contract.functions.usedHashes(
                digest
            ).call()
        )

        if already_used:
            raise ValueError(
                "Invoice hash already registered."
            )

        function = self.contract.functions.registerInvoice(
            invoice_id,
            digest
        )

        tx_hash = self.send_transaction(function)

        return {
            "invoice_id": invoice_id,
            "invoice_hash": "0x" + digest.hex(),
            "status": "VERIFIED",
            "transaction_hash": tx_hash
        }

    # Finance invoice
    def finance_invoice(self, invoice_id):

        function = self.contract.functions.financeInvoice(
            invoice_id
        )

        return self.send_transaction(function)

    # Mark invoice as repaid
    def mark_repaid(self, invoice_id):

        function = self.contract.functions.markRepaid(
            invoice_id
        )

        return self.send_transaction(function)

    # Check invoice status
    def get_invoice_status(self, invoice_id):

        exists, status = (
            self.contract.functions.checkInvoice(
                invoice_id
            ).call()
        )

        if not exists:
            return {
                "invoice_id": invoice_id,
                "exists": False,
                "status": "NOT_REGISTERED"
            }

        record = self.contract.functions.getInvoice(
            invoice_id
        ).call()

        return {
            "invoice_id": invoice_id,
            "exists": True,
            "invoice_hash": "0x" + record[0].hex(),
            "registered_by": record[1],
            "financed_by": record[2],
            "status": STATUS[int(status)]
        }
