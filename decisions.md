#  Decisions

- Architecture: synthetic generator, validation component (feature builder, risk model with SHAP, duplicate check),
  invoice store, simulated officer, registry smart contract, simulated banks, evaluation.

- Storage: SQLite master, flat CSV for ML, JSON only if documents are rendered later.

- Chain stores only hash, status, bank_id, timestamp. Everything else is off-chain.

- Duplicate check: shingling, MinHash, LSH, plus numeric tolerance.

- Duplicates are compared against all statuses. Rejected invoices are not stored.

- After Repaid, new financing is rejected.

- Labels are imbalanced and class weights are used.

- Registry statuses: Verified, Financed, Repaid. No Created. Unverified invoices stay off-chain in the pipeline queue.

