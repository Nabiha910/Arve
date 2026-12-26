"""Minimal invoice_flat.csv and line_items.csv fields needed by validation_features.py."""

# All 40 content fields used by feature engineering and duplicate MinHash fingerprinting.
# submission_id, submitted_bank_id, and submission_date are handled separately.
FORM_CONTENT_COLS = [
    # Invoice core (14 including auto-computed n_lines)
    "invoice_no",
    "invoice_date",
    "seller",
    "buyer",
    "order_no",
    "incoterm",
    "payment_term",
    "port_of_loading",
    "port_of_destination",
    "total_value",
    "currency",
    "weight",
    "total_qty",
    "n_lines",
    # Order document (7)
    "order_order_no",
    "order_order_date",
    "order_seller",
    "order_buyer",
    "order_incoterm",
    "order_payment_term",
    "order_currency",
    # Packing list (5)
    "packing_invoice_no",
    "packing_pl_date",
    "packing_total_weight",
    "packing_seller_reference",
    "packing_buyer_reference",
    # Transport doc BL/AWB (6)
    "transport_bl_date",
    "transport_shipper",
    "transport_consignee",
    "transport_port_of_loading",
    "transport_port_of_discharge",
    "transport_gross_weight",
    # Customs declaration / GD (7)
    "declaration_invoice_no",
    "declaration_gd_date",
    "declaration_consignor",
    "declaration_consignee",
    "declaration_gross_weight",
    "declaration_total_qty",
    "declaration_total_value",
    # Financial instrument (1, optional)
    "instrument_value",
]

# Grouped fields for simple manual entry sections in the Streamlit UI.
FORM_SECTIONS = {
    "Invoice": [
        ("invoice_no", "Invoice No"),
        ("invoice_date", "Invoice Date (YYYY-MM-DD)"),
        ("seller", "Seller"),
        ("buyer", "Buyer"),
        ("order_no", "Order No"),
        ("incoterm", "Incoterm"),
        ("payment_term", "Payment Term"),
        ("port_of_loading", "Port of Loading"),
        ("port_of_destination", "Port of Destination"),
        ("total_value", "Total Value"),
        ("currency", "Currency"),
        ("weight", "Weight"),
        ("total_qty", "Total Qty"),
    ],
    "Order (PO)": [
        ("order_order_no", "Order No"),
        ("order_order_date", "Order Date"),
        ("order_seller", "Order Seller"),
        ("order_buyer", "Order Buyer"),
        ("order_incoterm", "Order Incoterm"),
        ("order_payment_term", "Order Payment Term"),
        ("order_currency", "Order Currency"),
    ],
    "Packing List": [
        ("packing_invoice_no", "PL Invoice No"),
        ("packing_pl_date", "PL Date"),
        ("packing_total_weight", "PL Total Weight"),
        ("packing_seller_reference", "PL Seller Reference"),
        ("packing_buyer_reference", "PL Buyer Reference"),
    ],
    "Transport (BL / AWB)": [
        ("transport_bl_date", "BL/AWB Date"),
        ("transport_shipper", "Shipper"),
        ("transport_consignee", "Consignee"),
        ("transport_port_of_loading", "Port of Loading"),
        ("transport_port_of_discharge", "Port of Discharge"),
        ("transport_gross_weight", "Gross Weight"),
    ],
    "Declaration (GD)": [
        ("declaration_invoice_no", "GD Invoice No"),
        ("declaration_gd_date", "GD Date"),
        ("declaration_consignor", "Consignor"),
        ("declaration_consignee", "Consignee"),
        ("declaration_gross_weight", "GD Gross Weight"),
        ("declaration_total_qty", "GD Total Qty"),
        ("declaration_total_value", "GD Total Value"),
    ],
    "Financial Instrument (optional)": [
        ("instrument_value", "Instrument Value"),
    ],
}

LINE_ITEM_COLS = [
    "line_no",
    "hs_code",
    "description",
    "qty",
    "unit",
    "unit_price",
    "line_total",
]

# Columns expected by arve.validation_features.preprocess_documents even if blank.
EXTRA_FLAT_DEFAULTS = {
    "po_date": "",
    "final_recipient_name": "",
    "order_payment_due_date": "",
    "order_shipment_deadline": "",
    "declaration_bl_date": "",
    "instrument_issue_date": "",
    "instrument_validity": "",
    "number_of_goods": "",
    "order_lead_time_days": "",
    "packing_packages_count": "",
    "packing_net_weight": "",
    "transport_packages_count": "",
    "declaration_packages_count": "",
    "declaration_freight_value": "",
    "declaration_insurance_value": "",
    "declaration_other_charges": "",
    "instrument_quantity": "",
    "instrument_price": "",
}
