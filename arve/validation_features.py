"""Build validation-checker features from invoice and supporting documents."""

from difflib import SequenceMatcher

import numpy as np
import pandas as pd


DATE_COLUMNS = (
    "invoice_date",
    "po_date",
    "submission_date",
    "order_order_date",
    "order_payment_due_date",
    "order_shipment_deadline",
    "packing_pl_date",
    "transport_bl_date",
    "declaration_gd_date",
    "declaration_bl_date",
    "instrument_issue_date",
    "instrument_validity",
)

NUMERIC_COLUMNS = (
    "total_value",
    "weight",
    "number_of_goods",
    "total_qty",
    "order_lead_time_days",
    "packing_packages_count",
    "packing_net_weight",
    "packing_total_weight",
    "transport_packages_count",
    "transport_gross_weight",
    "declaration_packages_count",
    "declaration_gross_weight",
    "declaration_freight_value",
    "declaration_insurance_value",
    "declaration_other_charges",
    "declaration_total_qty",
    "declaration_total_value",
    "instrument_value",
    "instrument_quantity",
    "instrument_price",
    "n_lines",
)

NAME_COLUMNS = (
    "seller",
    "buyer",
    "final_recipient_name",
    "order_seller",
    "order_buyer",
    "packing_seller_reference",
    "packing_buyer_reference",
    "transport_shipper",
    "transport_consignee",
    "declaration_consignor",
    "declaration_consignee",
)


def preprocess_documents(flat, line_items, normalizer):
    flat = flat.fillna("").astype(str).apply(lambda column: column.str.strip())
    line_items = line_items.fillna("").astype(str).apply(
        lambda column: column.str.strip()
    )

    clean = flat.copy()
    for column in DATE_COLUMNS:
        clean[f"{column}_dt"] = clean[column].map(
            lambda value: pd.Timestamp(normalizer.date(value)) if value else pd.NaT
        )
    for column in NUMERIC_COLUMNS:
        clean[f"{column}_num"] = clean[column].map(
            lambda value: (
                float(normalizer.amount(value)) if value else np.nan
            )
        )
    for column in NAME_COLUMNS:
        clean[f"{column}_n"] = clean[column].map(normalizer.name)

    line_items = line_items.copy()
    for column in ("qty", "unit_price", "line_total"):
        line_items[f"{column}_num"] = line_items[column].map(
            lambda value: (
                float(normalizer.amount(value)) if value else np.nan
            )
        )
    line_items["desc_n"] = line_items["description"].map(normalizer.description)
    return clean, line_items


def _similarity(left, right):
    return [
        SequenceMatcher(None, left_value, right_value).ratio()
        for left_value, right_value in zip(left, right)
    ]


def _minimum_similarity(base, other_columns):
    return np.minimum.reduce(
        [_similarity(base, other_column) for other_column in other_columns]
    )


def build_document_features(clean):
    features = pd.DataFrame({"submission_id": clean["submission_id"]})

    features["invoice_no_match"] = (
        (clean["invoice_no"] == clean["packing_invoice_no"])
        & (clean["invoice_no"] == clean["declaration_invoice_no"])
    ).astype(int)
    features["invoice_no_sim"] = np.minimum(
        _similarity(clean["invoice_no"], clean["packing_invoice_no"]),
        _similarity(clean["invoice_no"], clean["declaration_invoice_no"]),
    )
    features["order_no_match"] = (
        clean["order_no"] == clean["order_order_no"]
    ).astype(int)

    features["total_value_diff"] = (
        clean["total_value_num"] - clean["declaration_total_value_num"]
    )
    features["total_value_rel_diff"] = (
        features["total_value_diff"] / clean["declaration_total_value_num"]
    )
    features["qty_diff"] = clean["total_qty_num"] - clean["declaration_total_qty_num"]

    features["weight_diff_pl"] = (
        clean["weight_num"] - clean["packing_total_weight_num"]
    )
    features["weight_diff_bl"] = (
        clean["weight_num"] - clean["transport_gross_weight_num"]
    )
    features["weight_diff_decl"] = (
        clean["weight_num"] - clean["declaration_gross_weight_num"]
    )

    features["seller_match"] = (
        clean["seller_n"] == clean["order_seller_n"]
    ).astype(int)
    features["buyer_match"] = (
        clean["buyer_n"] == clean["order_buyer_n"]
    ).astype(int)
    features["seller_sim_min"] = _minimum_similarity(
        clean["seller_n"],
        [
            clean["order_seller_n"],
            clean["packing_seller_reference_n"],
            clean["transport_shipper_n"],
            clean["declaration_consignor_n"],
        ],
    )
    features["buyer_sim_min"] = _minimum_similarity(
        clean["buyer_n"],
        [
            clean["order_buyer_n"],
            clean["packing_buyer_reference_n"],
            clean["transport_consignee_n"],
            clean["declaration_consignee_n"],
        ],
    )
    features["consignee_match"] = (
        (clean["buyer_n"] == clean["transport_consignee_n"])
        & (clean["buyer_n"] == clean["declaration_consignee_n"])
    ).astype(int)

    features["inv_vs_order_days"] = (
        clean["invoice_date_dt"] - clean["order_order_date_dt"]
    ).dt.days
    features["inv_vs_ship_days"] = (
        clean["invoice_date_dt"] - clean["transport_bl_date_dt"]
    ).dt.days
    features["inv_vs_gd_days"] = (
        clean["invoice_date_dt"] - clean["declaration_gd_date_dt"]
    ).dt.days
    features["inv_vs_pl_days"] = (
        clean["invoice_date_dt"] - clean["packing_pl_date_dt"]
    ).dt.days
    features["date_order_valid"] = (
        (features["inv_vs_order_days"] >= 0)
        & (features["inv_vs_ship_days"] <= 0)
        & (features["inv_vs_gd_days"] <= 0)
    ).astype(int)

    features["currency_match"] = (
        clean["currency"] == clean["order_currency"]
    ).astype(int)
    features["incoterm_match"] = (
        clean["incoterm"] == clean["order_incoterm"]
    ).astype(int)
    features["payment_term_match"] = (
        clean["payment_term"] == clean["order_payment_term"]
    ).astype(int)
    features["port_match"] = (
        clean["port_of_loading"] == clean["transport_port_of_loading"]
    ).astype(int)
    features["destination_match"] = (
        clean["port_of_destination"] == clean["transport_port_of_discharge"]
    ).astype(int)

    has_instrument = clean["instrument_value"] != ""
    features["has_instrument"] = has_instrument.astype(int)
    features["instrument_value_diff"] = (
        clean["total_value_num"] - clean["instrument_value_num"]
    ).where(has_instrument, 0.0)
    return features


def build_line_features(clean, line_items):
    invoice_lines = line_items.loc[line_items["doc_type"] == "invoice"]
    order_lines = line_items.loc[
        line_items["doc_type"] == "order",
        ["doc_id", "line_no", "hs_code", "desc_n", "unit_price_num", "qty_num"],
    ].add_prefix("o_")

    matched = invoice_lines.merge(
        clean[["submission_id", "order_no"]], on="submission_id"
    )
    matched = matched.merge(
        order_lines,
        left_on=["order_no", "line_no"],
        right_on=["o_doc_id", "o_line_no"],
        how="left",
    )
    matched["price_rel"] = matched["unit_price_num"] / matched["o_unit_price_num"] - 1
    matched["qty_rel"] = matched["qty_num"] / matched["o_qty_num"] - 1
    matched["hs_mismatch"] = (matched["hs_code"] != matched["o_hs_code"]).astype(int)
    matched["desc_mismatch"] = (
        matched["desc_n"] != matched["o_desc_n"]
    ).astype(int)
    matched["line_calc_err"] = (
        matched["qty_num"] * matched["unit_price_num"] - matched["line_total_num"]
    ).abs()

    aggregate = (
        matched.groupby("submission_id")
        .agg(
            max_abs_price_rel=("price_rel", lambda values: values.abs().max()),
            max_abs_qty_rel=("qty_rel", lambda values: values.abs().max()),
            hs_code_mismatch_lines=("hs_mismatch", "sum"),
            desc_mismatch_lines=("desc_mismatch", "sum"),
            line_calc_err_max=("line_calc_err", "max"),
            line_total_sum=("line_total_num", "sum"),
        )
        .reset_index()
    )
    order_counts = line_items.loc[line_items["doc_type"] == "order"].groupby(
        "doc_id"
    ).size()
    aggregate = aggregate.merge(
        clean[["submission_id", "order_no", "n_lines_num", "total_value_num"]],
        on="submission_id",
    )
    aggregate["n_lines_diff"] = aggregate["n_lines_num"] - aggregate["order_no"].map(
        order_counts
    )
    aggregate["total_vs_lines_diff"] = (
        aggregate["total_value_num"] - aggregate["line_total_sum"]
    )
    return aggregate.drop(
        columns=["order_no", "n_lines_num", "total_value_num", "line_total_sum"]
    )


def build_validation_features(flat, line_items, normalizer):
    clean, line_items = preprocess_documents(flat, line_items, normalizer)
    document_features = build_document_features(clean)
    line_features = build_line_features(clean, line_items)
    features = document_features.merge(
        line_features, on="submission_id", how="left", validate="one_to_one"
    )
    return clean, line_items, features
