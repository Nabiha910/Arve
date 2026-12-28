
# import json
# import os

# from pathlib import Path
# from web3 import Web3
# from dotenv import load_dotenv


# ROOT = Path(__file__).resolve().parents[1]

# load_dotenv(ROOT / ".env")

# artifact_path = (
#     ROOT
#     / "artifacts"
#     / "contracts"
#     / "TradeFinanceRegistry.sol"
#     / "TradeFinanceRegistry.json"
# )

# rpc_url = os.getenv("RPC_URL")
# private_key = os.getenv("OWNER_PRIVATE_KEY")

# if not private_key:
#     raise ValueError("OWNER_PRIVATE_KEY missing.")

# if not artifact_path.exists():
#     raise FileNotFoundError(
#         "Compile the contract before deployment."
#     )

# w3 = Web3(
#     Web3.HTTPProvider(rpc_url)
# )

# if not w3.is_connected():
#     raise ConnectionError("Hardhat node not connected.")

# with open(artifact_path) as file:
#     artifact = json.load(file)

# owner = w3.eth.account.from_key(
#     private_key
# )

# contract = w3.eth.contract(
#     abi=artifact["abi"],
#     bytecode=artifact["bytecode"]
# )

# transaction = contract.constructor().build_transaction({

#     "from": owner.address,

#     "nonce": w3.eth.get_transaction_count(
#         owner.address,
#         "pending"
#     ),

#     "chainId": w3.eth.chain_id,

#     "gas": 3000000,

#     "gasPrice": w3.eth.gas_price
# })

# signed = owner.sign_transaction(
#     transaction
# )

# tx_hash = w3.eth.send_raw_transaction(
#     signed.raw_transaction
# )

# receipt = w3.eth.wait_for_transaction_receipt(
#     tx_hash
# )

# if receipt["status"] != 1:
#     raise RuntimeError("Deployment failed.")

# print("Contract deployed successfully!")

# print("Contract address:")
# receipt["contractAddress"]
# print("Transaction:")
# print(w3.to_hex(tx_hash))

# print(
#     "\nAdd this address to your .env:"
# )

# print(
#     f"CONTRACT_ADDRESS={receipt["contractAddress"]}"
# )
"""Deploy the contract and write its address into .env."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv, set_key
from web3 import Web3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from blockchain import load_artifact

load_dotenv(ROOT / ".env")

w3 = Web3(Web3.HTTPProvider(os.getenv("RPC_URL") or "http://127.0.0.1:8545"))
if not w3.is_connected():
    raise ConnectionError("Start the node first: npx hardhat node")

owner = w3.eth.account.from_key(os.environ["OWNER_PRIVATE_KEY"])
artifact = load_artifact()
contract = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
transaction = contract.constructor().build_transaction({
    "from": owner.address,
    "nonce": w3.eth.get_transaction_count(owner.address, "pending"),
    "chainId": w3.eth.chain_id,
    # "gasPrice": w3.eth.gas_price,
     "gasPrice": int(os.getenv("GAS_PRICE", w3.eth.gas_price)),
})
signed = owner.sign_transaction(transaction)
receipt = w3.eth.wait_for_transaction_receipt(w3.eth.send_raw_transaction(signed.raw_transaction))
address = receipt["contractAddress"]
if address is None:
    raise RuntimeError("Deployment failed: no contract address.")
set_key(ROOT / ".env", "CONTRACT_ADDRESS", address, quote_mode="never")
print("Deployed. CONTRACT_ADDRESS saved to .env:", address)