"""SQLite master schema and explicit, leakage-safe CSV allowlists."""

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE parties (
    party_id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('exporter', 'importer')),
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    country TEXT NOT NULL,
    ntn TEXT,
    contact TEXT,
    iban TEXT,
    mobile TEXT,
    email TEXT,
    allowed_payment_modes TEXT
);

CREATE TABLE banks (
    bank_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    acronym TEXT NOT NULL UNIQUE
);

CREATE TABLE shipments (
    shipment_id TEXT PRIMARY KEY,
    family_id TEXT NOT NULL UNIQUE,
    exporter_id TEXT NOT NULL REFERENCES parties(party_id),
    importer_id TEXT NOT NULL REFERENCES parties(party_id),
    commodity_category TEXT NOT NULL,
    true_qty TEXT NOT NULL,
    true_value TEXT NOT NULL,
    currency TEXT NOT NULL,
    incoterm TEXT NOT NULL,
    payment_term TEXT NOT NULL,
    port_of_loading TEXT NOT NULL,
    port_of_discharge TEXT NOT NULL,
    destination_country TEXT NOT NULL,
    order_date TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    shipment_date TEXT NOT NULL,
    lead_time_days INTEGER NOT NULL,
    realization_due_date TEXT,
    docs_lodged_date TEXT NOT NULL,
    relationship TEXT NOT NULL,
    transport_mode TEXT NOT NULL
);

CREATE TABLE submissions (
    submission_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    invoice_id TEXT NOT NULL UNIQUE,
    submitted_bank_id TEXT NOT NULL REFERENCES banks(bank_id),
    submission_date TEXT NOT NULL,
    is_base INTEGER NOT NULL CHECK (is_base IN (0, 1))
);

CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL UNIQUE REFERENCES shipments(shipment_id),
    order_no TEXT NOT NULL UNIQUE,
    order_date TEXT NOT NULL,
    seller TEXT NOT NULL,
    buyer TEXT NOT NULL,
    payment_due_date TEXT,
    lead_time_days INTEGER NOT NULL,
    shipment_deadline TEXT NOT NULL,
    minimum_order_quantity TEXT,
    incoterm TEXT NOT NULL,
    payment_term TEXT NOT NULL,
    currency TEXT NOT NULL,
    lc_no TEXT
);

CREATE TABLE invoices (
    invoice_id TEXT PRIMARY KEY,
    submission_id TEXT NOT NULL UNIQUE REFERENCES submissions(submission_id),
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    invoice_no TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    seller TEXT NOT NULL,
    buyer TEXT NOT NULL,
    final_recipient_name TEXT NOT NULL,
    final_recipient_address TEXT NOT NULL,
    final_recipient_contact TEXT NOT NULL,
    order_no TEXT NOT NULL,
    po_date TEXT NOT NULL,
    incoterm TEXT NOT NULL,
    country_of_origin TEXT NOT NULL,
    port_of_loading TEXT NOT NULL,
    port_of_destination TEXT NOT NULL,
    total_value TEXT NOT NULL,
    payment_term TEXT NOT NULL,
    weight TEXT NOT NULL,
    reason_for_export TEXT,
    currency TEXT NOT NULL,
    number_of_goods TEXT NOT NULL
);

CREATE TABLE packing_lists (
    packing_list_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL UNIQUE REFERENCES shipments(shipment_id),
    pl_no TEXT NOT NULL UNIQUE,
    invoice_no TEXT NOT NULL,
    pl_date TEXT NOT NULL,
    packages_count INTEGER NOT NULL,
    net_weight TEXT NOT NULL,
    total_weight TEXT NOT NULL,
    package_type TEXT NOT NULL,
    dimensions TEXT NOT NULL,
    packaging_instructions TEXT NOT NULL,
    markings TEXT NOT NULL,
    seller_reference TEXT NOT NULL,
    buyer_reference TEXT NOT NULL,
    transporter_reference TEXT NOT NULL
);

CREATE TABLE transport_docs (
    transport_doc_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL UNIQUE REFERENCES shipments(shipment_id),
    doc_kind TEXT NOT NULL CHECK (doc_kind IN ('BL', 'AWB')),
    bl_no TEXT NOT NULL UNIQUE,
    bl_date TEXT NOT NULL,
    transport_mode TEXT NOT NULL,
    shipper TEXT NOT NULL,
    consignee TEXT NOT NULL,
    destination_country TEXT NOT NULL,
    port_of_loading TEXT NOT NULL,
    port_of_discharge TEXT NOT NULL,
    vessel_or_flight TEXT NOT NULL,
    packages_count INTEGER NOT NULL,
    gross_weight TEXT NOT NULL,
    container_no TEXT
);

CREATE TABLE declarations (
    declaration_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL UNIQUE REFERENCES shipments(shipment_id),
    gd_no TEXT NOT NULL UNIQUE,
    gd_date TEXT NOT NULL,
    declaration_type TEXT NOT NULL,
    transport_mode TEXT NOT NULL,
    bl_no TEXT NOT NULL,
    bl_date TEXT NOT NULL,
    port_of_shipment TEXT NOT NULL,
    destination_country TEXT NOT NULL,
    packages_count INTEGER NOT NULL,
    package_type TEXT NOT NULL,
    consignor TEXT NOT NULL,
    consignee TEXT NOT NULL,
    invoice_no TEXT NOT NULL,
    gross_weight TEXT NOT NULL,
    freight_value TEXT NOT NULL,
    insurance_value TEXT NOT NULL,
    other_charges TEXT NOT NULL,
    total_qty TEXT NOT NULL,
    total_value TEXT NOT NULL,
    fi_number TEXT
);

CREATE TABLE financial_instruments (
    fi_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL UNIQUE REFERENCES shipments(shipment_id),
    number TEXT UNIQUE,
    issue_date TEXT,
    value TEXT,
    quantity TEXT,
    price TEXT,
    validity TEXT,
    payment_mode TEXT,
    bank_id TEXT REFERENCES banks(bank_id)
);

CREATE TABLE line_items (
    line_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    submission_id TEXT REFERENCES submissions(submission_id),
    doc_type TEXT NOT NULL CHECK (doc_type IN ('order', 'invoice', 'packing_list', 'declaration')),
    doc_id TEXT NOT NULL,
    line_no INTEGER NOT NULL,
    hs_code TEXT NOT NULL,
    description TEXT NOT NULL,
    qty TEXT NOT NULL,
    unit TEXT NOT NULL,
    unit_price TEXT NOT NULL,
    line_total TEXT NOT NULL,
    CHECK (
        (doc_type = 'invoice' AND submission_id IS NOT NULL)
        OR (doc_type != 'invoice' AND submission_id IS NULL)
    )
);

CREATE TABLE labels (
    invoice_id TEXT PRIMARY KEY REFERENCES invoices(invoice_id),
    is_altered TEXT NOT NULL CHECK (is_altered IN ('Y', 'N')),
    alteration_type TEXT,
    is_duplicate TEXT NOT NULL CHECK (is_duplicate IN ('Y', 'N')),
    duplicate_type TEXT,
    original_invoice_id TEXT REFERENCES invoices(invoice_id),
    family_id TEXT NOT NULL,
    split TEXT NOT NULL CHECK (split IN ('train', 'val', 'test')),
    is_synthetic INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    source_submission_id TEXT REFERENCES submissions(submission_id)
);

CREATE TABLE mutation_log (
    mutation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL REFERENCES invoices(invoice_id),
    mutation_type TEXT NOT NULL,
    field TEXT NOT NULL,
    old TEXT,
    new TEXT,
    change_percent TEXT,
    forced_min_step INTEGER NOT NULL CHECK (forced_min_step IN (0, 1))
);

CREATE TABLE split (
    family_id TEXT PRIMARY KEY,
    split TEXT NOT NULL CHECK (split IN ('train', 'val', 'test'))
);

CREATE TABLE run_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX idx_submissions_shipment ON submissions(shipment_id);
CREATE INDEX idx_invoices_submission ON invoices(submission_id);
CREATE INDEX idx_lines_submission_type ON line_items(submission_id, doc_type);
CREATE INDEX idx_labels_split ON labels(split);
CREATE UNIQUE INDEX idx_support_line_number
    ON line_items(shipment_id, doc_type, doc_id, line_no) WHERE submission_id IS NULL;
CREATE UNIQUE INDEX idx_invoice_line_number
    ON line_items(submission_id, line_no) WHERE submission_id IS NOT NULL;
"""

TABLES = (
    "parties", "banks", "shipments", "submissions", "orders", "invoices",
    "packing_lists", "transport_docs", "declarations", "financial_instruments",
    "line_items", "labels", "mutation_log", "split", "run_metadata",
)

VISIBLE_EXPORTS = {
    "parties": (
        "role", "name", "address", "country", "ntn", "contact", "iban", "mobile",
        "email", "allowed_payment_modes",
    ),
    "banks": ("name", "acronym"),
    "submissions": ("submission_id", "submitted_bank_id", "submission_date"),
    "orders": (
        "order_no", "order_date", "seller", "buyer", "payment_due_date", "lead_time_days",
        "shipment_deadline", "minimum_order_quantity", "incoterm", "payment_term", "currency", "lc_no",
    ),
    "invoices": (
        "submission_id", "invoice_no", "invoice_date", "seller", "buyer",
        "final_recipient_name", "final_recipient_address", "final_recipient_contact",
        "order_no", "po_date", "incoterm", "country_of_origin", "port_of_loading",
        "port_of_destination", "total_value", "payment_term", "weight", "reason_for_export",
        "currency", "number_of_goods",
    ),
    "packing_lists": (
        "pl_no", "invoice_no", "pl_date", "packages_count", "net_weight", "total_weight",
        "package_type", "dimensions", "packaging_instructions", "markings",
        "seller_reference", "buyer_reference", "transporter_reference",
    ),
    "transport_docs": (
        "doc_kind", "bl_no", "bl_date", "transport_mode", "shipper", "consignee",
        "destination_country", "port_of_loading", "port_of_discharge", "vessel_or_flight",
        "packages_count", "gross_weight", "container_no",
    ),
    "declarations": (
        "gd_no", "gd_date", "declaration_type", "transport_mode", "bl_no", "bl_date",
        "port_of_shipment", "destination_country", "packages_count", "package_type",
        "consignor", "consignee", "invoice_no", "gross_weight", "freight_value",
        "insurance_value", "other_charges", "total_qty", "total_value", "fi_number",
    ),
    "financial_instruments": (
        "bank_name", "number", "issue_date", "value", "quantity", "price", "validity", "payment_mode",
    ),
    "line_items": (
        "submission_id", "doc_type", "doc_id", "line_no", "hs_code", "description",
        "qty", "unit", "unit_price", "line_total",
    ),
}

INVOICE_FLAT_COLUMNS = (
    "submission_id", "submitted_bank_id", "submission_date",
    "invoice_no", "invoice_date", "seller", "buyer", "final_recipient_name",
    "final_recipient_address", "final_recipient_contact", "order_no", "po_date", "incoterm",
    "country_of_origin", "port_of_loading", "port_of_destination", "total_value",
    "payment_term", "weight", "reason_for_export", "currency", "number_of_goods",
    "n_lines", "total_qty",
    "order_order_no", "order_order_date", "order_seller", "order_buyer",
    "order_payment_due_date", "order_lead_time_days", "order_shipment_deadline",
    "order_minimum_order_quantity", "order_incoterm", "order_payment_term", "order_currency",
    "order_lc_no",
    "packing_pl_no", "packing_invoice_no", "packing_pl_date", "packing_packages_count",
    "packing_net_weight", "packing_total_weight", "packing_package_type", "packing_dimensions",
    "packing_packaging_instructions", "packing_markings", "packing_seller_reference",
    "packing_buyer_reference", "packing_transporter_reference",
    "transport_doc_kind", "transport_bl_no", "transport_bl_date", "transport_transport_mode",
    "transport_shipper", "transport_consignee", "transport_destination_country",
    "transport_port_of_loading", "transport_port_of_discharge", "transport_vessel_or_flight",
    "transport_packages_count", "transport_gross_weight", "transport_container_no",
    "declaration_gd_no", "declaration_gd_date", "declaration_declaration_type",
    "declaration_transport_mode", "declaration_bl_no", "declaration_bl_date",
    "declaration_port_of_shipment", "declaration_destination_country",
    "declaration_packages_count", "declaration_package_type", "declaration_consignor",
    "declaration_consignee", "declaration_invoice_no", "declaration_gross_weight",
    "declaration_freight_value", "declaration_insurance_value", "declaration_other_charges",
    "declaration_total_qty", "declaration_total_value", "declaration_fi_number",
    "instrument_bank_name", "instrument_number", "instrument_issue_date", "instrument_value",
    "instrument_quantity", "instrument_price", "instrument_validity", "instrument_payment_mode",
)

HIDDEN_EXPORTS = {
    "labels": (
        "invoice_id", "is_altered", "alteration_type", "is_duplicate", "duplicate_type",
        "original_invoice_id", "family_id", "split", "is_synthetic", "source_submission_id",
    ),
    "mutation_log": (
        "mutation_id", "invoice_id", "mutation_type", "field", "old", "new",
        "change_percent", "forced_min_step",
    ),
    "split": ("family_id", "split"),
}

FORBIDDEN_FEATURE_TOKENS = (
    "shipment_id", "family_id", "party_id", "exporter_id", "importer_id", "invoice_id",
    "order_id", "packing_list_id", "transport_doc_id", "declaration_id", "fi_id", "line_id",
    "is_altered", "alteration_type", "is_duplicate", "duplicate_type", "original_invoice_id",
    "split", "source_submission_id", "is_synthetic", "true_qty", "true_value", "is_base",
)
