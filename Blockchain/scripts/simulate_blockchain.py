
import os
import sys

from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env")

from blockchain import BlockchainRegistry


bank_a = BlockchainRegistry(
    os.getenv("BANK_A_PRIVATE_KEY")
)

bank_b = BlockchainRegistry(
    os.getenv("BANK_B_PRIVATE_KEY")
)

# Sample record for an initial isolated test.
# Replace this with a row from your actual CSV afterward.

invoice = {
    "invoice_id": "INV-TEST-001",
    "seller": "ABC Traders",
    "buyer": "XYZ Imports",
    "amount": 50000,
    "currency": "USD"
}

invoice_id = invoice["invoice_id"]

# 1. Register invoice
print("\n1. Registering invoice...")

result = bank_a.register_invoice(
    invoice_id=invoice_id,
    invoice_data=invoice,
    ai_status="PASSED",
    duplicate_status="NOT_DUPLICATE",
    human_approval="APPROVED"
)

print(result)

# 2. Bank B checks invoice
print("\n2. Bank B checks invoice...")

print(
    bank_b.get_invoice_status(invoice_id)
)

# 3. Bank A finances invoice
print("\n3. Bank A finances invoice...")

print(
    bank_a.finance_invoice(invoice_id)
)

# 4. Bank B checks status
print("\n4. Updated status...")

print(
    bank_b.get_invoice_status(invoice_id)
)

# 5. Bank B attempts financing again
print("\n5. Bank B attempts duplicate financing...")

try:

    bank_b.finance_invoice(invoice_id)

except Exception as error:

    print("Transaction rejected as expected.")

    print(error)

# 6. Bank A marks invoice repaid
print("\n6. Marking invoice as repaid...")

print(
    bank_a.mark_repaid(invoice_id)
)

# 7. Final status
print("\n7. Final blockchain record...")

print(
    bank_b.get_invoice_status(invoice_id)
)
