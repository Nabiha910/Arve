#  Rules







##  Validation component
Features (cross-document mismatches): invoice vs order amount difference, quantity mismatch, date order valid or not,
name similarity of seller and buyer across documents, HS code match, currency match, Incoterm match, payment term match,
invoice_no match across documents, packages and weight match, invoice total vs declaration value difference.
Models: logistic regression, random forest, gradient boosting. Class weights for imbalance. No SMOTE.
Supervised learning, because labels are known in synthetic data.
Output: risk score plus SHAP reasons, each linked to a source document field.

## 7. Duplicate check
Normalize fields, build one string per invoice (seller NTN, buyer, invoice_no, date, total, currency, item descriptions).
Character shingles, then MinHash signatures, then LSH to find candidates. Add a numeric tolerance score for total and date.
Shingle size k, signature length and LSH bands and rows are tuned in cross-validation [OPEN].
Compare a new invoice against registered invoices of all statuses (Verified, Financed, Repaid) [D], and against invoices waiting
in the pipeline queue for officer review [A].
Rejected invoices are not stored [D].
Measure LSH recall against exact Jaccard similarity on a sample. Tune the threshold in cross-validation, never on test.
The matching runs off-chain. No dimensionality reduction step is needed. MinHash already compresses the shingle sets.

## 8. Registry
Statuses go forward only: Verified, Financed, Repaid [D]. There is no Created status.
An invoice is written to the registry only after it passed validation or an officer approved it. Its status is then Verified [D].
Before that the invoice is unverified. It exists only off-chain in the pipeline queue and is never on chain.
Rejected invoices are dropped (not stored) [D].
Financing is allowed only from Verified [A].
A financing request on Financed is rejected [V, proposal 5.6]. On Repaid it is also rejected [D default].
The chain stores only invoice_hash, status, bank_id and timestamp [D]. The hash comes from normalized key fields
(seller NTN, buyer, invoice_no, invoice_date, total, currency) [A].
Banks are separate accounts. Payments use a test token. The registry runs on a test network.

## 9. Officer simulation [OPEN]
Suggested default [A]: an officer who decides using the hidden label, with a configurable accuracy (for example 95 percent).
Decisions: approve, reject, request more information.

## 10. Split and cross-validation
- Split by family_id: a shipment and all its duplicate copies stay in the same split.
- Held-out alteration types appear only in the test set.
- Inside train plus validation use StratifiedGroupKFold with 5 folds: stratify by label, group by family_id.
- Extra: leave-one-alteration-type-out cross-validation to check generalization.
- The test set is never used for tuning.
- Report mean and std across folds and across seeds. Report the prevalence of each class in the test set.
- Metrics: precision, recall, F1 for altered and for duplicate invoices, and the false-positive rate on clean invoices.
- This replaces the single validation set in proposal section 5.8 with cross-validation. The proposal text needs one line changed.

## 11. Evaluation
Three setups: validation only, registry only, both. A table of case type vs which setup catches it.
Repeat financing test: submit the same invoice for financing from different banks and check that every repeat is rejected.
Sanity check: train a model on nuisance fields only (document number format, formatting). Accuracy must be near chance.

## 12. Out of scope
OCR. Real data. Real bank adoption. Form-E in the main flow. Road and rail transport.
