# ARVE Blockchain: Trade Finance Invoice Registry

## Purpose
Stops the same invoice from being financed twice by different banks, and keeps a record that one bank cannot quietly change.

## Flow
    app.py (officer clicks Approve or Reject)
      -> dashboard/db.py (saves the decision to SQLite and CSV)
      -> dashboard/blockchain_bridge.py (decides what goes on chain)
      -> Blockchain/blockchain.py (fingerprint, sign, send)
      -> Hardhat node (port 8545)
      -> TradeFinanceRegistry.sol (checks the rules, stores the record)

1. The officer adds an invoice and runs validation (alteration model and duplicate check).
2. The officer approves it.
3. Invoices flagged as altered or duplicate are BLOCKED and never reach the chain.
4. A keyed fingerprint is made from seller name + invoice number.
5. The deciding bank's key signs the transaction.
6. The contract checks that the bank is authorized and the ID and fingerprint are new.
7. A block is created with status VERIFIED.
8. Rejecting a registered, unfinanced invoice marks it CANCELLED. History is kept.

Contract statuses: VERIFIED -> FINANCED -> REPAID, or VERIFIED -> CANCELLED.
FINANCED and REPAID exist in the contract but the app has no buttons for them yet.

## Commands

### First time only (in `Blockchain/`)
    npm install
    py -m pip install web3 python-dotenv streamlit

The `.env` file needs: RPC_URL, OWNER_PRIVATE_KEY, INVOICE_HASH_SECRET.
CONTRACT_ADDRESS and missing bank keys are added by the scripts. Never share `.env`.

### Every time
Terminal 1, in `Blockchain/` (keep it open):

    npx hardhat node

Terminal 2, in `Blockchain/`:

    npx hardhat compile            (only after the contract changes)
    py -m scripts.deploy_contract  (once for each new node)
    py -m scripts.authorize_banks  (after deploying)
    py -m scripts.make_log         (sync and write the log)

Terminal 3, in the project root:

    streamlit run app.py

Stopping the node erases all blocks. Start it again, then deploy, authorize and run make_log.
Do not redeploy while the node is still running: that creates a new, empty contract.

## Files

| File | Purpose | Connected to |
| --- | --- | --- |
| `contracts/TradeFinanceRegistry.sol` | Rules, statuses, authorized banks, events | Called by `blockchain.py` |
| `blockchain.py` | Fingerprint, signing, sending and reading | Bridge and scripts |
| `../dashboard/blockchain_bridge.py` | Sends officer decisions to the chain; saves results in `blockchain_records` | `db.py`, `blockchain.py` |
| `../dashboard/db.py` | Stores invoices and decisions; calls the bridge | `app.py`, bridge |
| `scripts/deploy_contract.py` | Deploys the contract, saves its address in `.env` | `artifacts/`, node |
| `scripts/authorize_banks.py` | Gives each bank in `banks.csv` a wallet and permission | `data/seed_0/csv/banks.csv` |
| `scripts/make_log.py` | Registers missed invoices, writes `dashboard_data/blockchain_log.csv` | `db.py`, bridge |
| `hardhat.config.ts` | Solidity version and network settings | Hardhat |
| `package.json` | Hardhat packages | `npm install` |
| `artifacts/` | Compiled ABI and bytecode (generated) | Read by `blockchain.py` |
| `.env` | Keys, contract address, hash secret | Read by `blockchain.py` |

## How to check it works
- The Streamlit terminal prints `Blockchain: APP... REGISTERED` after Approve.
- `blockchain_log.csv` shows a block number and transaction hash.
- Ask the chain directly (replace the invoice ID):

      py -c "from blockchain import *; r=BlockchainRegistry(bank_private_key('BANK001')); print(r.get_invoice_status('APP00003')); print(r.history('APP00003'))"

## Log states
REGISTERED (on chain), BLOCKED (failed AI or duplicate check), CANCELLED (rejected later), FAILED (see the message).

## What goes on chain
Invoice ID, fingerprint, bank wallet address, status, and a cancel reason. No seller, buyer or amount.

## Limits
- One local node, so this is a prototype and not decentralized.
- AI and officer checks are enforced by the application, not by the contract.
- A changed invoice number gives a new fingerprint; the off-chain duplicate check covers that case.
- The dashboard login has no password, and all bank keys sit in one `.env` file.