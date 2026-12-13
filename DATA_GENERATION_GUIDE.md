# ARVE Synthetic Trade-Document Data Guide

## What this dataset is

ARVE is a prototype dataset for studying consistency checks across structured
export-trade documents and identifying altered or repeated invoice submissions.
It is entirely synthetic: the parties, bank profiles, contact details, document
numbers, transactions and records do not represent real people, accounts or
trade. It is **not real Pakistani trade data** and is **not evidence of real
model performance**. The project generates structured records; it does not
perform OCR or connect to live banks, customs systems or a registry.

This guide describes the 5,000-shipment, seed-0 dataset in
[`data/seed_0/`](data/seed_0/). The persisted run has 5,485 invoice
submissions: 4,474 clean, 748 altered and 263 duplicate submissions. This
includes 222 synthetic altered submissions added to development splits after
the 5,263 base submissions were generated and family-split. Unless a section
explicitly says otherwise, configured and achieved distribution details below
describe those base submissions; the synthetic additions are documented
separately. Counts and observed values were read from the run's SQLite
database, CSV files and run report. “Achieved” means measured in this one
synthetic run, not a population estimate.

Provenance tags mean:

| Tag | Meaning |
|---|---|
| `verified` | Supported by a named official or cited source. |
| `assumption` | A project choice or sampling parameter, not a measured population value. |
| `placeholder` | An unverified value accepted for this authorized synthetic run. |
| `design` | A synthetic schema, implementation or formatting choice. |
| `owner_input` | Explicit owner/delegate authorization or selection. |

Catalogue rows have `owner_input` approval in configuration and retain
`extracted_from_PCT_FY2025-26` as source provenance.

## Table relationships and visibility

### Entity relationship diagram

`shipments` is hidden truth. A shipment is a family; it can have multiple
submissions. One invoice belongs to each submission, and supporting documents
are shared by all submissions for the shipment. `line_items` stores both
submission-specific invoice lines and shipment-level supporting-document
lines.

```mermaid
erDiagram
    PARTIES ||--o{ SHIPMENTS : exporter_id
    PARTIES ||--o{ SHIPMENTS : importer_id
    SHIPMENTS ||--o{ SUBMISSIONS : shipment_id
    BANKS ||--o{ SUBMISSIONS : submitted_bank_id
    SUBMISSIONS ||--|| INVOICES : submission_id
    SHIPMENTS ||--o{ INVOICES : shipment_id
    SHIPMENTS ||--|| ORDERS : shipment_id
    SHIPMENTS ||--|| PACKING_LISTS : shipment_id
    SHIPMENTS ||--|| TRANSPORT_DOCS : shipment_id
    SHIPMENTS ||--|| DECLARATIONS : shipment_id
    SHIPMENTS ||--o| FINANCIAL_INSTRUMENTS : shipment_id
    BANKS ||--o{ FINANCIAL_INSTRUMENTS : bank_id
    SHIPMENTS ||--o{ LINE_ITEMS : supporting_lines
    SUBMISSIONS ||--o{ LINE_ITEMS : invoice_lines
    INVOICES ||--|| LABELS : invoice_id
    INVOICES ||--o{ MUTATION_LOG : invoice_id
    INVOICES ||--o{ LABELS : original_invoice_id
    SHIPMENTS ||--|| SPLIT : family_id
    RUN_METADATA

    classDef hidden fill:#f5d6d6,stroke:#8b1e1e;
    class SHIPMENTS,LABELS,MUTATION_LOG,SPLIT,RUN_METADATA hidden;
```

### Parent/child coverage in the generated database

The share is the number of parent rows with at least one matching child divided
by the eligible parent rows. “Parties (exporters/importers)” means parents
restricted to that role. The original-invoice relation counts parents referenced
by at least one duplicate label. Line-item relations distinguish shared support
lines from invoice lines.

| Parent table | Child table | Join key | Cardinality | Parents with child |
|---|---|---|---|---:|
| Parties (exporters) | Shipments | `party_id` → `exporter_id` | 1:many | 300/300 (100%) |
| Parties (importers) | Shipments | `party_id` → `importer_id` | 1:many | 600/600 (100%) |
| Banks | Submissions | `bank_id` → `submitted_bank_id` | 1:many | 14/14 (100%) |
| Banks | Financial instruments | `bank_id` → `bank_id` | 1:many | 14/14 (100%) |
| Shipments | Submissions | `shipment_id` → `shipment_id` | 1:many | 5,000/5,000 (100%) |
| Submissions | Invoices | `submission_id` → `submission_id` | 1:1 | 5,485/5,485 (100%) |
| Shipments | Invoices | `shipment_id` → `shipment_id` | 1:many | 5,000/5,000 (100%) |
| Shipments | Orders | `shipment_id` → `shipment_id` | 1:1 | 5,000/5,000 (100%) |
| Shipments | Packing lists | `shipment_id` → `shipment_id` | 1:1 | 5,000/5,000 (100%) |
| Shipments | Transport documents | `shipment_id` → `shipment_id` | 1:1 | 5,000/5,000 (100%) |
| Shipments | Declarations | `shipment_id` → `shipment_id` | 1:1 | 5,000/5,000 (100%) |
| Shipments | Financial instruments | `shipment_id` → `shipment_id` | 1:1, optional | 2,448/5,000 (48.96%) |
| Shipments | Supporting line items | `shipment_id` → `shipment_id` | 1:many | 5,000/5,000 (100%) |
| Submissions | Invoice line items | `submission_id` → `submission_id` | 1:many | 5,485/5,485 (100%) |
| Invoices | Labels | `invoice_id` → `invoice_id` | 1:1 | 5,485/5,485 (100%) |
| Invoices | Mutation log | `invoice_id` → `invoice_id` | 1:many, optional | 853/5,485 (15.55%) |
| Original invoices | Duplicate labels | `invoice_id` → `original_invoice_id` | 1:many, optional | 255/5,485 (4.65%) |
| Shipments/families | Split | `family_id` → `family_id` | 1:1 | 5,000/5,000 (100%) |

### Database row counts

| SQLite table | Rows | Visibility |
|---|---:|---|
| `banks` | 14 | Visible bank reference fields |
| `declarations` | 5,000 | Visible document |
| `financial_instruments` | 2,448 | Visible document; absent when not generated |
| `invoices` | 5,485 | Visible document |
| `labels` | 5,485 | Hidden evaluation labels |
| `line_items` | 38,717 | Visible document lines |
| `mutation_log` | 1,999 | Hidden audit log |
| `orders` | 5,000 | Visible document |
| `packing_lists` | 5,000 | Visible document |
| `parties` | 900 | Visible party details; party IDs are not exported |
| `run_metadata` | 6 | Internal run metadata, not a feature export |
| `shipments` | 5,000 | Hidden truth and linkage |
| `split` | 5,000 | Hidden family split |
| `submissions` | 5,485 | Visible submission details |
| `transport_docs` | 5,000 | Visible document |

### Visible feature exports

The CSV exporter uses explicit field allowlists. These visible document and
party fields are the feature inputs; hidden truth, labels, mutation details,
family assignment and split are not features. The join IDs explicitly included
in an export (such as `submission_id`) are not the hidden linkage IDs.

| CSV | Visible columns |
|---|---|
| `banks.csv` | `name`, `acronym` |
| `parties.csv` | `role`, `name`, `address`, `country`, `ntn`, `contact`, `iban`, `mobile`, `email`, `allowed_payment_modes` |
| `submissions.csv` | `submission_id`, `submitted_bank_id`, `submission_date` |
| `invoices.csv` | `submission_id`, `invoice_no`, `invoice_date`, `seller`, `buyer`, `final_recipient_name`, `final_recipient_address`, `final_recipient_contact`, `order_no`, `po_date`, `incoterm`, `country_of_origin`, `port_of_loading`, `port_of_destination`, `total_value`, `payment_term`, `weight`, `reason_for_export`, `currency`, `number_of_goods` |
| `orders.csv` | `order_no`, `order_date`, `seller`, `buyer`, `payment_due_date`, `lead_time_days`, `shipment_deadline`, `minimum_order_quantity`, `incoterm`, `payment_term`, `currency`, `lc_no` |
| `line_items.csv` | `submission_id`, `doc_type`, `doc_id`, `line_no`, `hs_code`, `description`, `qty`, `unit`, `unit_price`, `line_total` |
| `packing_lists.csv` | `pl_no`, `invoice_no`, `pl_date`, `packages_count`, `net_weight`, `total_weight`, `package_type`, `dimensions`, `packaging_instructions`, `markings`, `seller_reference`, `buyer_reference`, `transporter_reference` |
| `transport_docs.csv` | `doc_kind`, `bl_no`, `bl_date`, `transport_mode`, `shipper`, `consignee`, `destination_country`, `port_of_loading`, `port_of_discharge`, `vessel_or_flight`, `packages_count`, `gross_weight`, `container_no` |
| `declarations.csv` | `gd_no`, `gd_date`, `declaration_type`, `transport_mode`, `bl_no`, `bl_date`, `port_of_shipment`, `destination_country`, `packages_count`, `package_type`, `consignor`, `consignee`, `invoice_no`, `gross_weight`, `freight_value`, `insurance_value`, `other_charges`, `total_qty`, `total_value`, `fi_number` |
| `financial_instruments.csv` | `bank_name`, `number`, `issue_date`, `value`, `quantity`, `price`, `validity`, `payment_mode` |
| `invoice_flat.csv` | `submission_id`, `submitted_bank_id`, `submission_date`, `invoice_no`, `invoice_date`, `seller`, `buyer`, `final_recipient_name`, `final_recipient_address`, `final_recipient_contact`, `order_no`, `po_date`, `incoterm`, `country_of_origin`, `port_of_loading`, `port_of_destination`, `total_value`, `payment_term`, `weight`, `reason_for_export`, `currency`, `number_of_goods`, `n_lines`, `total_qty`, `order_order_no`, `order_order_date`, `order_seller`, `order_buyer`, `order_payment_due_date`, `order_lead_time_days`, `order_shipment_deadline`, `order_minimum_order_quantity`, `order_incoterm`, `order_payment_term`, `order_currency`, `order_lc_no`, `packing_pl_no`, `packing_invoice_no`, `packing_pl_date`, `packing_packages_count`, `packing_net_weight`, `packing_total_weight`, `packing_package_type`, `packing_dimensions`, `packing_packaging_instructions`, `packing_markings`, `packing_seller_reference`, `packing_buyer_reference`, `packing_transporter_reference`, `transport_doc_kind`, `transport_bl_no`, `transport_bl_date`, `transport_transport_mode`, `transport_shipper`, `transport_consignee`, `transport_destination_country`, `transport_port_of_loading`, `transport_port_of_discharge`, `transport_vessel_or_flight`, `transport_packages_count`, `transport_gross_weight`, `transport_container_no`, `declaration_gd_no`, `declaration_gd_date`, `declaration_declaration_type`, `declaration_transport_mode`, `declaration_bl_no`, `declaration_bl_date`, `declaration_port_of_shipment`, `declaration_destination_country`, `declaration_packages_count`, `declaration_package_type`, `declaration_consignor`, `declaration_consignee`, `declaration_invoice_no`, `declaration_gross_weight`, `declaration_freight_value`, `declaration_insurance_value`, `declaration_other_charges`, `declaration_total_qty`, `declaration_total_value`, `declaration_fi_number`, `instrument_bank_name`, `instrument_number`, `instrument_issue_date`, `instrument_value`, `instrument_quantity`, `instrument_price`, `instrument_validity`, `instrument_payment_mode` |

`invoice_flat.csv` has 5,485 rows and 90 columns: one row per invoice submission,
with invoice fields, line counts and prefixed joins to the order, packing,
transport, declaration and optional instrument. It is a convenience view over
the visible documents, not an additional source of independent records.

### Hidden tables, columns and files

The entire `shipments` table is hidden truth. In particular, `shipment_id`,
`family_id`, `exporter_id`, `importer_id`, true quantity/value, relationship,
and shipment-level sampling fields do not appear in feature exports. Party
primary keys (`party_id`) and invoice/database row IDs are not exported as
features. Labels, original-invoice links, mutation log values and family split
assignments are evaluation-only.

The `csv/hidden/` directory contains:

| Hidden CSV | Rows and columns |
|---|---|
| `labels.csv` | 5,485 rows: `invoice_id`, `is_altered`, `alteration_type`, `is_duplicate`, `duplicate_type`, `original_invoice_id`, `family_id`, `split`, `is_synthetic`, `source_submission_id` |
| `mutation_log.csv` | 1,999 rows: `mutation_id`, `invoice_id`, `mutation_type`, `field`, `old`, `new`, `change_percent`, `forced_min_step` |
| `split.csv` | 5,000 rows: `family_id`, `split` |

`mutation_log.csv` is an audit trail, never a feature. For numeric mutations,
`change_percent` is the actual signed percentage on the primary `unit_price`
or `qty` field. `forced_min_step` is stored as `1` for true and `0` for false;
all log rows for a forced numeric mutation carry the same flag.

## Distributions and sampling

For weighted categories, “configured” gives the configured relative weights;
percentages are normalized over the active values. Achieved percentages use
the records in this run. Provenance is shown for each setting. A configured
weight is not a claim about actual trade.

### Shipment categories and lines

The “other non-textile” category is excluded. Its configured weight is not
reallocated to a new category; the remaining configured weights sum to 87 and
are normalized to 100%.

| Category | Configured weight (normalized %) | Achieved shipments (share) | Provenance |
|---|---:|---:|---|
| Knitwear | 20 (22.99%) | 1,149 (22.98%) | assumption |
| Readymade garments | 16 (18.39%) | 920 (18.40%) | assumption |
| Bed wear | 10 (11.49%) | 575 (11.50%) | assumption |
| Cotton cloth | 6 (6.90%) | 345 (6.90%) | assumption |
| Cotton yarn | 5 (5.75%) | 287 (5.74%) | assumption |
| Other made-up textile articles | 3 (3.45%) | 172 (3.44%) | assumption |
| Non-basmati rice | 8 (9.20%) | 460 (9.20%) | assumption |
| Basmati rice | 6 (6.90%) | 345 (6.90%) | assumption |
| Petroleum products | 4 (4.60%) | 230 (4.60%) | assumption |
| Leather goods | 5 (5.75%) | 287 (5.74%) | assumption |
| Surgical and sports goods | 4 (4.60%) | 230 (4.60%) | assumption |

| Invoice lines | Configured weight | Achieved count (base submissions only) | Provenance |
|---:|---:|---:|---|
| 1 | 40 | 2,396 (45.53%) | assumption |
| 2 | 30 | 1,582 (30.06%) | assumption |
| 3 | 15 | 845 (16.05%) | assumption |
| 4 | 10 | 338 (6.42%) | assumption |
| 5 | 5 | 102 (1.94%) | assumption |

Line-count weights are capped and renormalized to the number of distinct
approved codes in a category. This changes the achieved aggregate line mix;
the one-code basmati pool can only produce a one-line invoice.

### Quantities, prices and approved HS choices

Quantity and unit price are lognormal. Configured `sigma` is the log-scale
standard deviation. The achieved medians and log sigmas below were measured
from the shared order lines (the unaltered truth), with invoice-currency prices
converted back to USD using the configured FX rates. Rounding and the finite
sample cause the measured values to differ from configuration.

| Category (unit) | Configured quantity median / sigma | Achieved quantity median / sigma | Configured USD price median / sigma | Achieved USD price median / sigma | Provenance |
|---|---:|---:|---:|---:|---|
| Knitwear (DOZ) | 3,000 / 0.8 | 3,103 / 0.787 | 55 / 0.35 | 54.96 / 0.358 | placeholder |
| Readymade garments (DOZ) | 2,500 / 0.8 | 2,492 / 0.795 | 70 / 0.4 | 69.36 / 0.420 | placeholder |
| Bed wear (SET) | 4,000 / 0.8 | 3,881.5 / 0.796 | 12 / 0.4 | 11.92 / 0.391 | placeholder |
| Cotton cloth (M) | 60,000 / 0.7 | 61,167 / 0.722 | 1.6 / 0.3 | 1.61 / 0.301 | placeholder |
| Cotton yarn (KG) | 25,000 / 0.7 | 24,577 / 0.736 | 3.2 / 0.2 | 3.17 / 0.205 | placeholder |
| Other made-up textile articles (NO) | 8,000 / 0.8 | 7,677 / 0.781 | 3 / 0.4 | 3.19 / 0.416 | placeholder |
| Non-basmati rice (MT) | 100 / 0.7 | 100 / 0.700 | 450 / 0.1 | 450.10 / 0.101 | placeholder |
| Basmati rice (MT) | 75 / 0.7 | 75 / 0.716 | 1,000 / 0.12 | 991.74 / 0.116 | placeholder |
| Petroleum products (MT) | 3,000 / 0.8 | 2,816.5 / 0.778 | 600 / 0.15 | 590.24 / 0.149 | placeholder |
| Leather goods (PAIR) | 2,000 / 0.8 | 2,086 / 0.806 | 25 / 0.4 | 25.27 / 0.418 | placeholder |
| Surgical and sports goods (NO) | 5,000 / 0.8 | 4,994 / 0.794 | 6 / 0.5 | 5.67 / 0.514 | placeholder |

Quantities are whole units except rice, which uses 25 MT steps. The HS choice is
uniform within each category (`assumption`). The observed order-line counts
per code were:

| Category | Approved code: observed order-line count |
|---|---|
| Knitwear | 61091000: 662; 61051000: 694; 61102000: 689 |
| Readymade garments | 62034200: 428; 62046290: 466; 62033200: 443; 62043200: 443 |
| Bed wear | 63022100: 225; 63023110: 245; 63023130: 243; 63023150: 247; 63023190: 240 |
| Cotton cloth | 52083200: 149; 52085200: 159; 52082100: 141; 52094200: 153; 52091200: 163 |
| Cotton yarn | 52051200: 123; 52051300: 125; 52052200: 117; 52052300: 129; 52053200: 120 |
| Other made-up textile articles | 63079090: 68; 63071090: 61; 63013000: 79; 63052000: 84; 63079080: 63 |
| Non-basmati rice | 10063090: 257; 10062000: 275; 10064000: 262 |
| Basmati rice | 10063010: 345 |
| Petroleum products | 27101941: 97; 27101942: 99; 27101931: 93; 27101210: 99; 27101911: 108 |
| Leather goods | 42032100: 136; 42032910: 153; 42032920: 137; 42032990: 143 |
| Surgical and sports goods | 90189020: 75; 90189030: 80; 90189040: 87; 95066210: 81; 95066910: 77; 95069920: 80 |

These are eight-digit codes selected from the Pakistan Customs Tariff FY
2025–26. Basmati has one approved code, 10063010, on tariff page 25; this is
the intentional one-code exception. See the page references in
[References](#references).

### Destination and currency

Category/destination coupling is applied before destination sampling: textile
categories use the textile destination subset; rice and petroleum use the bulk
subset; leather and surgical/sports goods use the full distribution. The
coupling is an `assumption`; configured destination weights and achieved
shipment shares are:

| Destination | Configured weight | Achieved shipments (share) | Provenance |
|---|---:|---:|---|
| USA | 25 | 1,205 (24.10%) | assumption |
| GBR | 10 | 507 (10.14%) | assumption |
| CHN | 10 | 800 (16.00%) | assumption |
| DEU | 9 | 463 (9.26%) | assumption |
| NLD | 8 | 377 (7.54%) | assumption |
| ARE | 5 | 204 (4.08%) | assumption |
| AR1 | 4 | 172 (3.44%) | assumption |
| ITA | 6 | 239 (4.78%) | assumption |
| ESP | 6 | 291 (5.82%) | assumption |
| FRA | 4 | 178 (3.56%) | assumption |
| BEL | 3 | 160 (3.20%) | assumption |
| SAU | 4 | 151 (3.02%) | assumption |
| BGD | 3 | 127 (2.54%) | assumption |
| TUR | 3 | 126 (2.52%) | assumption |

Currency is drawn conditionally on destination. Each achieved entry gives
count and share within its destination:

| Destination | Configured currency weights | Achieved currency counts (within-destination shares) | Provenance |
|---|---|---|---|
| USA | USD 100 | USD 1,205 (100%) | assumption |
| GBR | GBP 80 / USD 20 | GBP 401 (79.09%) / USD 106 (20.91%) | assumption |
| CHN | USD 90 / CNY 10 | USD 736 (92.00%) / CNY 64 (8.00%) | assumption |
| DEU | EUR 75 / USD 25 | EUR 337 (72.79%) / USD 126 (27.21%) | assumption |
| NLD | EUR 75 / USD 25 | EUR 279 (74.01%) / USD 98 (25.99%) | assumption |
| ARE | USD 85 / AED 15 | USD 176 (86.27%) / AED 28 (13.73%) | assumption |
| AR1 | USD 85 / AED 15 | USD 146 (84.88%) / AED 26 (15.12%) | assumption |
| ITA | EUR 75 / USD 25 | EUR 184 (76.99%) / USD 55 (23.01%) | assumption |
| ESP | EUR 75 / USD 25 | EUR 224 (76.98%) / USD 67 (23.02%) | assumption |
| FRA | EUR 75 / USD 25 | EUR 140 (78.65%) / USD 38 (21.35%) | assumption |
| BEL | EUR 75 / USD 25 | EUR 118 (73.75%) / USD 42 (26.25%) | assumption |
| SAU | USD 90 / SAR 10 | USD 134 (88.74%) / SAR 17 (11.26%) | assumption |
| BGD | USD 100 | USD 127 (100%) | assumption |
| TUR | USD 100 | USD 126 (100%) | assumption |

Invoice-currency prices use these configured FX rates (`placeholder`). The
run report records the same accepted input rates; the exported rows contain the
converted prices, not an independent market exchange-rate observation.

| Currency | Configured USD conversion rate | Value recorded for this run | Provenance |
|---|---:|---:|---|
| USD | 1 | 1 | placeholder |
| EUR | 0.90 | 0.90 | placeholder |
| GBP | 0.78 | 0.78 | placeholder |
| AED | 3.6725 | 3.6725 | placeholder |
| SAR | 3.75 | 3.75 | placeholder |
| CNY | 7.2 | 7.2 | placeholder |

### Payment terms and Incoterms

Payment terms incompatible with an exporter's allowed payment modes are
filtered **before** weighted sampling. This exporter-specific rule is in the
generator, not in the addendum. Therefore the achieved payment mix differs
from the configured normalized mix. The counts and shares below are per
shipment:

| Payment term | Configured normalized weight | Achieved count (share) | Provenance |
|---|---:|---:|---|
| OA | 37.11% | 2,485 (49.70%) | assumption |
| DA | 20.62% | 742 (14.84%) | assumption |
| SFC | 12.37% | 534 (10.68%) | assumption |
| UFC | 10.31% | 446 (8.92%) | assumption |
| ADV | 8.25% | 365 (7.30%) | assumption |
| DP | 5.15% | 192 (3.84%) | assumption |
| CAD | 5.15% | 169 (3.38%) | assumption |
| WP | 1.03% | 67 (1.34%) | assumption |

| Incoterm | Configured weight | Achieved shipments (share) | Provenance |
|---|---:|---:|---|
| FOB | 55 | 2,743 (54.86%) | assumption |
| CIF | 15 | 734 (14.68%) | assumption |
| CFR | 10 | 487 (9.74%) | assumption |
| FCA | 8 | 414 (8.28%) | assumption |
| EXW | 5 | 258 (5.16%) | assumption |
| DDP | 4 | 207 (4.14%) | assumption |
| CIP | 2 | 121 (2.42%) | assumption |
| CPT | 1 | 36 (0.72%) | assumption |

The used payment set is OA, DA, SFC, UFC, ADV, DP, CAD and WP. SPKR, UPKR,
CEA and PKR are unused; DAP and DPU are unused. Financial instruments exist
for 2,448 shipments, an achieved share of 48.96%. OA and WP have no instrument
in this run.

### Transport modes and ports

Rice and petroleum shipments are forced to maritime mode. The configured
85/15 mode mix applies to non-bulk categories; the all-shipment achieved mode
mix consequently differs.

| Mode | Configured non-bulk weight | Achieved all shipments | Achieved non-bulk shipments | Provenance |
|---|---:|---:|---:|---|
| Maritime (`1`) | 85% | 4,380 (87.60%) | 3,345/3,965 (84.36%) | assumption |
| Air (`4`) | 15% | 620 (12.40%) | 620/3,965 (15.64%) | assumption |

Pakistani loading-port weights are conditional on mode:

| Mode | Port | Configured weight | Achieved count (within-mode share) | Provenance |
|---|---|---:|---:|---|
| Maritime | KEXP | 50 | 2,193 (50.07%) | assumption |
| Maritime | KPQE | 25 | 1,104 (25.21%) | assumption |
| Maritime | LDRY | 5 | 208 (4.75%) | assumption |
| Maritime | SDRY | 5 | 231 (5.27%) | assumption |
| Maritime | FDRY | 5 | 199 (4.54%) | assumption |
| Maritime | MDRY | 5 | 230 (5.25%) | assumption |
| Maritime | GDRY | 5 | 215 (4.91%) | assumption |
| Air | KAFE | 50 | 306 (49.35%) | assumption |
| Air | LAFU | 25 | 166 (26.77%) | assumption |
| Air | IAFU | 15 | 91 (14.68%) | assumption |
| Air | PAFU | 5 | 23 (3.71%) | assumption |
| Air | RAFU | 5 | 34 (5.48%) | assumption |

The port of discharge is selected uniformly among the configured ports for the
destination and mode (`design`). Achieved counts for each selected port are:

| Destination | Sea: port=count | Air: port=count |
|---|---|---|
| AR1 | Jebel Ali=169 | Dubai=3 |
| ARE | Khalifa Port=198 | Abu Dhabi=6 |
| BEL | Antwerp=142 | Brussels=18 |
| BGD | Chittagong=122 | Dhaka=5 |
| CHN | Qingdao=352; Shanghai=385 | Shanghai Pudong=63 |
| DEU | Bremerhaven=206; Hamburg=185 | Frankfurt=72 |
| ESP | Barcelona=139; Valencia=111 | Madrid=41 |
| FRA | Le Havre=74; Marseille=70 | Paris Charles de Gaulle=34 |
| GBR | Felixstowe=204; Southampton=232 | London Heathrow=71 |
| ITA | Genoa=105; La Spezia=89 | Milan Malpensa=45 |
| NLD | Amsterdam=147; Rotterdam=177 | Amsterdam Schiphol=53 |
| SAU | Dammam=66; Jeddah=82 | Jeddah=3 |
| TUR | Istanbul Ambarli=57; Mersin=66 | Istanbul=3 |
| USA | Los Angeles=534; New York=468 | New York JFK=203 |

### Dates, lead time and due dates

The shipment date is drawn uniformly over the configured period. Dates derived
from it are not clipped to that period. Offsets below are measured from the
SQLite dates; for decorated printed dates, the corresponding generated dates
are normalized first.

| Date/offset | Configured value | Achieved in this run | Provenance |
|---|---|---|---|
| Shipment date | 2025-07-01 through 2026-06-30, uniform | 2025-07-01 through 2026-06-30 | assumption |
| Order lead time | Lognormal median 45 days, sigma 0.4; clip 15–150 | min 15, median 45, mean 48.6352, max 150 days | assumption |
| Invoice before shipment | 0–5 whole days | min 0, median 2, max 5 days | assumption |
| Declaration date | Uniform from invoice date through shipment date | shipment minus declaration: 0–5 days; median 1 | design |
| Document lodgment | 1–14 days after shipment | min 1, median 8, max 14 days | verified |
| Financial instrument issue | 1–10 days after order | min 1, median 5.5, max 10 days (2,448 instruments) | assumption |
| Instrument validity | 10–30 days after shipment | min 10, median 20, max 30 days | assumption |
| Shipment deadline | 0–14 days after shipment | min 0, median 7, max 14 days | design |
| Duplicate arrival | 1–90 days after original | min 1, median 47, mean 45.98, max 90 days | assumption |
| Date formats | ISO, day/month/year, day-abbreviated-month/year; 40% alternate | 22,053/55,253 date values non-ISO (39.91%) | assumption |

Realization/payment due limits and observed offsets from shipment are:

| Payment term | Configured limit | Achieved due-date offsets | Provenance |
|---|---:|---:|---|
| SFC | 45 days | 23–45 days, 534 due dates | verified |
| DP | 45 days | 23–45 days, 192 due dates | verified |
| CAD | 45 days | 23–45 days, 169 due dates | verified |
| UFC | 135 days | 68–135 days, 446 due dates | verified |
| OA | 120 days | 60–120 days, 2,485 due dates | verified |
| DA | 120 days | 60–120 days, 742 due dates | verified |
| ADV | no due date | null | design |
| WP | no due date | null | design |

The lower ends are the configured half-limit, rounded to whole days. The
discounted-bill policy is unused. These are synthetic date mechanics, not
observations of exporter behavior.

### Freight, insurance, exporter relationship and skew

| Sampled field | Configured value | Achieved value in this run | Provenance |
|---|---|---|---|
| Freight fraction | Uniform 2–6% for CFR/CIF/CPT/CIP/DDP; zero otherwise | 1,585 eligible declarations: 2.001–5.998%; all other terms zero | assumption |
| Insurance fraction | Uniform 0.2–0.5% for CIF/CIP/DDP; zero otherwise | 1,062 eligible declarations: 0.200–0.500%; all other terms zero | assumption |
| Other charges | 0.00 | 0.00 | assumption |
| Exporter relationship | NRP 90, AFF 8, HOF 2 | NRP 4,502 (90.04%); AFF 404 (8.08%); HOF 94 (1.88%) | assumption |
| Parties | 300 exporters and 600 importers | 300 exporters, 600 importers, 900 total | assumption |
| Exporter city | Uniform over Karachi, Lahore, Faisalabad, Sialkot, Multan, Gujranwala | Faisalabad 49; Gujranwala 46; Karachi 48; Lahore 49; Multan 52; Sialkot 56 exporters | assumption |
| Exporter skew | 300 exporters; top 10% target 50%; tolerance 2 percentage points | Top 30 exporters have 2,500/5,000 shipments (50%); exponent 0.816824 | assumption |
| Bank selection | Uniform over 14 configured banks | All 14 received submissions; per-bank submissions range 345–406 | assumption |
| Importer names | Two different words and one trade word; unique names | 600 unique importer parties across the configured destination countries | design |

### Packaging and document presentation

Packaging weight values are placeholders. The configured quantities mean net
kilograms per unit and units per package. Achieved package counts are shipment
counts; achieved gross multipliers are observed `total_weight / net_weight`
minima and maxima.

| Category | Configured kg/unit; units/package; type | Achieved packages | Achieved gross multiplier range | Provenance |
|---|---|---:|---:|---|
| Knitwear | 3.0; 10; carton | 1,149 cartons | 1.0301–1.1198 | placeholder |
| Readymade garments | 4.0; 10; carton | 920 cartons | 1.0301–1.1199 | placeholder |
| Bed wear | 2.0; 20; carton | 575 cartons | 1.0300–1.1197 | placeholder |
| Cotton cloth | 0.25; 100; roll | 345 rolls | 1.0302–1.1197 | placeholder |
| Cotton yarn | 1.0; 100; bale | 287 bales | 1.0301–1.1200 | placeholder |
| Other made-up textile articles | 0.3; 50; carton | 172 cartons | 1.0300–1.1199 | placeholder |
| Non-basmati rice | 1,000; 0.05 MT; bag | 460 bags | 1.0301–1.1199 | placeholder |
| Basmati rice | 1,000; 0.05 MT; bag | 345 bags | 1.0302–1.1199 | placeholder |
| Petroleum products | 1,000; 0.2 MT; drum | 230 drums | 1.0306–1.1197 | placeholder |
| Leather goods | 0.8; 20; carton | 287 cartons | 1.0305–1.1200 | placeholder |
| Surgical and sports goods | 0.5; 50; carton | 230 cartons | 1.0305–1.1198 | placeholder |

The configured gross multiplier is uniform from 1.03 to 1.12. Dimensions in cm
are design values: carton 60 x 40 x 40; bale 100 x 60 x 60; bag 80 x 50 x 20;
roll 120 x 40 x 40; pallet 120 x 100 x 150; drum 58 x 58 x 88.

Configured formatting-noise rates and directly measured visible indicators
are shown below. The indicators use exported rows without counting the
duplicated `invoice_flat.csv` view. For amount separators, the denominator is
only amounts large enough to display a thousands separator. Description
comparison is literal text against the configured description for its HS code.
Some indicators overlap, so they are not additive.

| Formatting field | Configured rate | Achieved visible indicator | Provenance |
|---|---:|---|---|
| Company suffix variants | 30% | 8,362/55,789 party-name renderings (14.99%) matched a noncanonical suffix | assumption |
| Personal name spelling | 5% | 0/55,789 renderings contained a configured personal-name variant | assumption |
| Date format | 40% alternate | 22,053/55,253 non-ISO date values (39.91%) | assumption |
| Thousands separators | 30% | 16,260/53,945 amounts of at least 1,000 had separators (30.14%) | assumption |
| Description wording | 20% | 10,663/38,286 descriptions differed literally from the configured HS description (27.85%) | assumption |
| Whitespace/case | 10% | 5,663/55,789 party-name renderings had visible doubled/outer spaces or full uppercase (10.15%) | assumption |

## Labels, mutations, duplicates and splits

Allocation uses exact quotas, not independent per-record coin flips. With
5,263 base submissions, the achieved labels before synthetic augmentation are:

| Base label | Count | Share of base submissions |
|---|---:|---:|
| Clean | 4,474 | 84.99% |
| Altered | 526 | 9.99% |
| Duplicate | 263 | 5.00% |

Synthetic augmentation adds 222 altered non-duplicate invoices, so the final
dataset has 748 altered submissions. The original clean and duplicate rows are
retained.

Alterations are mutually exclusive with duplicates, and each alteration type
has an exact quota:

| Alteration | Count | Configured behavior / size |
|---|---:|---|
| `amount_changed` | 88 | Change one invoice-line unit price. Increase probability 70%; decrease 30%. Subtle probability 30%, log-uniform 0.1–3%; otherwise increase 3–300% or decrease 3–90%. Minimum unit price 0.01 in invoice currency. |
| `quantity_changed` | 88 | Change one invoice-line quantity. Increase/decrease each 50%. Subtle probability 30%, log-uniform 0.1–2%; otherwise log-uniform 2–50%. Whole units, minimum 1; rice remains in 25 MT multiples. |
| `item_changed` | 88 | Replace one line's HS code and description only; 50% another code in the same category, 50% a different category. |
| `date_order_broken` | 88 | Change invoice date by 1–60 whole days, before the order date or after shipment date. |
| `party_name_changed` | 87 | Change seller or buyer; 50% another canonical same-role party, otherwise edit 1–2 letters in the name base. |
| `invoice_no_changed` | 87 | Change 1–2 digits on the invoice only. |

Subtle changes and numeric sizes are log-uniform. The percentages in the table
are configuration parameters, not realized value differences for each case.

### M5b numeric rounding and forced minimum step

For an `amount_changed` or `quantity_changed` mutation, if the sampled change
rounds to the old value, the generator tries the remaining invoice lines in
random order and draws a fresh size for each candidate. If no line produces a
change, it applies the smallest step in the sampled direction on the line with
the largest quantity (price mutation) or largest unit price (quantity
mutation): 0.01 in invoice currency, one whole quantity unit, or 25 MT for
rice. If a decrease reaches the minimum value, the fallback switches to an
increase. The resulting signed
`change_percent` is computed from the actual old and new primary values.
`forced_min_step` is logged on every row for that mutation. The validator
requires every logged change to be real and checks the forced-step log.
Other invalid mutations still stop after the configured retry limit.

| Mutation type | Forced minimum-step cases |
|---|---:|
| `amount_changed` | 0 |
| `quantity_changed` | 8 |
| `item_changed` | 0 |
| `date_order_broken` | 0 |
| `party_name_changed` | 0 |
| `invoice_no_changed` | 0 |

### Duplicates

Duplicates copy only earlier clean base invoices, never another duplicate or
an altered invoice. A duplicate gets a new invoice/submission ID; its order,
packing list, transport record, declaration and instrument remain shared with
its shipment. The original arrives earlier, and duplicate arrival is 1–90 days
after it.

| Duplicate kind | Configured share | Achieved count |
|---|---:|---:|
| Exact copy | 30% | 79 |
| Near copy | 40% | 105 |
| Other-bank resubmission | 30% | 79 |

Near-copy changes have this configured and achieved mix:

| Near-copy field | Configured share | Achieved count |
|---|---:|---:|
| Invoice number | 40% | 42 |
| Total (one line price scaled 1–5%) | 30% | 32 |
| Invoice date (shifted earlier 1–10 days, while remaining after order) | 30% | 31 |

Other-bank resubmissions use a different bank. Exact and near copies use the
same bank with configured probability 50%.

### Family splits

Splits are by shipment family, so every submission and duplicate in one family
has the same split. Configured proportions are train 60%, validation 20%, test
20%. In the base data, families with `quantity_changed` or
`party_name_changed` are assigned to test; synthetic copies of these alteration
types are subsequently added only to train and validation. Synthetic copies
retain their source family and split.

| Split | Configured family share | Achieved families | Achieved submissions |
|---|---:|---:|---:|
| Train | 60% | 3,000 | 3,338 |
| Validation | 20% | 1,000 | 1,103 |
| Test | 20% | 1,000 | 1,044 |

### Persisted development augmentation

Augmentation runs by default after family splits are assigned. With fixed seed
42, for each of train and validation the generator selects
`ROUND_HALF_UP(clean_non_duplicate_count * 0.03)` source invoices for each
alteration type. Party-name and quantity sources are disjoint within each
split. Sources must be clean, non-duplicate, non-synthetic invoices. Each
copy keeps the source family and split, receives a new submission ID, and is
labelled `is_altered=Y`, `is_duplicate=N`, and `is_synthetic=1`. The source
submission is recorded in `source_submission_id`.

| Split | `party_name_changed` | `quantity_changed` | Total synthetic rows |
|---|---:|---:|---:|
| Train | 83 | 83 | 166 |
| Validation | 28 | 28 | 56 |
| Test | 0 | 0 | 0 |
| **Total** | **111** | **111** | **222** |

Only the invoice is mutated; supporting documents stay unchanged. Quantity
mutations use the normal invoice mutation behavior, including recomputing line
and invoice totals. Features are recalculated from the persisted documents,
not edited directly. The validator checks quotas, clean source eligibility,
source disjointness, family/split retention, and absence of synthetic test
rows. The base alteration counts and generated distribution tables above
exclude these synthetic copies unless explicitly noted.

## Known deviations and limitations

- The payment-mode filter is exporter-specific and occurs before payment-term
  sampling; it is not stated in the addendum. The configured/achieved payment
  table above records its effect.
- Eight base quantity mutations required a forced minimum step; no base amount
  mutation did. Synthetic quantity mutations added 11 more affected invoices.
  These cases are explicitly logged.
- Quantity, price, FX and packaging values are placeholders, not verified
  market data. Categorical weights, due-date fractions, charge fractions and
  many other distribution choices are assumptions. Verified source context
  does not verify those chosen synthetic weights.
- This directory contains the authorized 5,000-shipment seed-0 run. Seeds 1
  through 4 were not generated by this run.
- Basmati has only one approved tariff code, so basmati invoices are capped at
  one line. The one-code exception is intentional.
- Some configured outcomes differ materially in this finite run. Category
  coupling changes destination shares; rice/petroleum are forced to maritime;
  line-count caps change the aggregate line mix; exporter-specific payment
  filtering changes the payment mix. The tables above keep configured and
  achieved values side by side rather than treating them as equal.
- A value or percentage measured from this synthetic seed is not evidence
  about actual Pakistani trade, bank practices or future model quality.

## References

The source names below are the sources named by the project specifications.
They support the document context and cited rules, not the synthetic
distribution weights unless explicitly stated.

| Source | What it supports and which values it backs |
|---|---|
| State Bank of Pakistan, *Foreign Exchange Manual*, Chapter 12 | PSW/export process, financial-instrument context and time limits. Supports the 14-day document-lodgment rule and payment realization limits used for the configured due-date terms. |
| State Bank of Pakistan, FE Circular No. 01 of 2018, Annexure I, *E-Form Data File Specification v1.2* | Option-list context for payment terms, transport modes, currencies, units, relationships and the Incoterms 2000-based list. It does not verify the synthetic weights or current real-world usage. |
| International Trade Centre, February 2024 handbook | General invoice, packing-list and declaration contents used as document-field context. |
| Pakistan Single Window website | Process context for the structured export declaration flow and financial-instrument payment modes. |
| Pakistan Bureau of Statistics and State Bank of Pakistan FY2025–26 releases | Broad export commodity and destination rankings used as context. They do not validate the project's exact category or destination weights. |
| FBR, *Pakistan Customs Tariff FY 2025–26* | Source of the selected HS codes. Catalogue page references: knitwear 155–156; readymade garments 158–159; bed wear 161–162; cotton cloth 136–137; cotton yarn 133–134; other made-up textile articles 161 and 163; both rice categories 25; petroleum products 48; leather goods 116; surgical and sports goods 309, 322–323. |
| TDAP monthly reports for November and December 2025 | Support the candidate commodity headings named for catalogue review; they do not establish the synthetic category weights. |
