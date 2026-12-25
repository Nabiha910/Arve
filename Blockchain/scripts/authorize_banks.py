
import os

from pathlib import Path
from dotenv import load_dotenv

import sys
sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

from blockchain import BlockchainRegistry


ROOT = Path(__file__).resolve().parents[1]

load_dotenv(ROOT / ".env")

owner = BlockchainRegistry(
    os.getenv("OWNER_PRIVATE_KEY")
)

bank_a = BlockchainRegistry(
    os.getenv("BANK_A_PRIVATE_KEY")
)

bank_b = BlockchainRegistry(
    os.getenv("BANK_B_PRIVATE_KEY")
)

print("Authorizing Bank A...")

print(
    owner.authorize_bank(
        bank_a.account.address
    )
)

print("Authorizing Bank B...")

print(
    owner.authorize_bank(
        bank_b.account.address
    )
)

print("\nBank authorization completed.")

print(
    "Bank A:",
    bank_a.contract.functions.authorizedBanks(
        bank_a.account.address
    ).call()
)

print(
    "Bank B:",
    bank_b.contract.functions.authorizedBanks(
        bank_b.account.address
    ).call()
)
