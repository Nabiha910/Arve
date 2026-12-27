# """ARVE Bank Officer Dashboard (Streamlit).

# Run with:
#     streamlit run app.py

# Reuses arve.normalization, arve.validation_features, saved RF bundle,
# and MinHash duplicate checking. Never modifies master.sqlite3 or shows labels.
# """

# from __future__ import annotations

# from datetime import date
# import json
# from pathlib import Path
# import random
# import sys
# from typing import Any

# import joblib
# import matplotlib.pyplot as plt
# import numpy as np
# import pandas as pd
# from dashboard.blockchain_bridge import chain_status, finance, repay, chain_banks

# # SHAP measures how much each feature pushed a prediction toward altered or clean.
# # We use it for both per-invoice waterfall plots and global importance charts.
# import shap
# import streamlit as st

# ROOT = Path(__file__).resolve().parent
# if str(ROOT) not in sys.path:
#     sys.path.insert(0, str(ROOT))

# from arve.config import load_config
# from arve.normalization import Normalizer
# from arve.validation_features import build_validation_features
# from dashboard.db import (
#     add_invoice,
#     get_invoice,
#     init_db,
#     list_invoices,
#     save_validation_result,
#     set_officer_decision,
# )
# from dashboard.duplicate_checker import DuplicateIndex
# from dashboard.form_schema import (
#     EXTRA_FLAT_DEFAULTS,
#     FORM_CONTENT_COLS,
#     FORM_SECTIONS,
#     LINE_ITEM_COLS,
# )

# CONFIG_PATH = ROOT / "config.yaml"
# DATA_DIR = ROOT / "data" / "seed_0"
# DATABASE_PATH = DATA_DIR / "master.sqlite3"
# CSV_DIR = DATA_DIR / "csv"
# FLAT_CSV_PATH = CSV_DIR / "invoice_flat.csv"
# LINE_ITEMS_CSV_PATH = CSV_DIR / "line_items.csv"
# BANKS_CSV_PATH = CSV_DIR / "banks.csv"
# SPLIT_CSV_PATH = CSV_DIR / "hidden" / "split.csv"
# MODEL_BUNDLE_PATH = ROOT / "models" / "rf_validation_bundle.joblib"
# LOGO_PATH = ROOT / "ARVE.jpg"


# def inject_banking_css() -> None:
#     st.markdown(
#         """
#         <style>
#         html, body, [class*="css"] {
#             font-size: 13px !important;
#             color: #1E293B;
#         }
#         [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
#             background-color: #EDEEEE !important;
#         }
#         .block-container {
#             padding-top: 1.2rem !important;
#             padding-bottom: 1.5rem !important;
#             max-width: 1360px;
#         }
#         h1 { font-size: 1.35rem !important; font-weight: 700 !important; color: #0F3D75 !important; margin-bottom: 0.15rem !important; }
#         h2 { font-size: 1.05rem !important; font-weight: 600 !important; color: #0F3D75 !important; margin-bottom: 0.4rem !important; }
#         h3 { font-size: 0.95rem !important; font-weight: 600 !important; color: #0F3D75 !important; margin-bottom: 0.35rem !important; }
#         h4 { font-size: 0.88rem !important; font-weight: 600 !important; color: #1E3A5F !important; margin-top: 0.6rem !important; margin-bottom: 0.3rem !important; }
#         p, label, .stCaption, .stMarkdown { font-size: 13px !important; }
#         .stButton > button {
#             font-size: 12.5px !important;
#             padding: 0.35rem 0.75rem !important;
#             border-radius: 5px !important;
#         }
#         .stButton > button[kind="secondary"] {
#             background-color: #FFFFFF !important;
#             border-color: #CBD5E1 !important;
#             color: #1E293B !important;
#         }
#         .stButton > button[kind="primary"] {
#             background-color: #0F4C81 !important;
#             border-color: #0F4C81 !important;
#             color: #FFFFFF !important;
#         }
#         .stButton > button[kind="primary"]:hover {
#             background-color: #0B3A63 !important;
#             border-color: #0B3A63 !important;
#         }
#         [data-testid="stVerticalBlockBorderWrapper"] {
#             background-color: #FFFFFF !important;
#             border-color: #D5DCE6 !important;
#             border-radius: 6px !important;
#         }
#         .stTextInput input {
#             font-size: 12.5px !important;
#             padding: 0.35rem 0.55rem !important;
#             background-color: #FFFFFF !important;
#         }
#         </style>
#         """,
#         unsafe_allow_html=True,
#     )


# # ---------------------------------------------------------------------------
# # Cached loaders (loaded once per app process, not on every button click)
# # ---------------------------------------------------------------------------

# @st.cache_resource
# def load_banks() -> list[tuple[str, str]]:
#     df = pd.read_csv(BANKS_CSV_PATH, dtype=str)
#     return [(r["bank_id"], f"{r['bank_id']} - {r['name']} ({r['acronym']})") for _, r in df.iterrows()]


# @st.cache_resource
# def load_normalizer() -> Normalizer:
#     config = load_config(CONFIG_PATH).data
#     return Normalizer(config)


# @st.cache_resource
# def load_model_bundle() -> dict[str, Any]:
#     if not MODEL_BUNDLE_PATH.exists():
#         raise FileNotFoundError(
#             f"Model bundle not found at {MODEL_BUNDLE_PATH}. Run: python dashboard/train_model.py"
#         )
#     bundle = joblib.load(MODEL_BUNDLE_PATH)
#     classifier = bundle["estimator"].named_steps["model"]
#     bundle["explainer"] = shap.TreeExplainer(classifier)
#     return bundle


# @st.cache_resource
# def load_duplicate_index() -> DuplicateIndex:
#     return DuplicateIndex(FLAT_CSV_PATH, DATABASE_PATH)


# @st.cache_resource
# def load_sample_tables() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
#     flat_df = pd.read_csv(FLAT_CSV_PATH, dtype=str).fillna("")
#     lines_df = pd.read_csv(LINE_ITEMS_CSV_PATH, dtype=str).fillna("")

#     # Read split.csv only in the backend to filter "Fill sample" to test rows.
#     # Split names and labels are never shown anywhere in the UI.
#     import sqlite3
#     conn = sqlite3.connect(f"file:{DATABASE_PATH}?mode=ro", uri=True)
#     try:
#         rows = conn.execute(
#             """
#             SELECT s.submission_id
#             FROM labels l
#             JOIN invoices i ON i.invoice_id = l.invoice_id
#             JOIN submissions s ON s.submission_id = i.submission_id
#             WHERE l.split = 'test'
#             """
#         ).fetchall()
#     finally:
#         conn.close()
#     test_ids = [str(r[0]) for r in rows if str(r[0]) in set(flat_df["submission_id"])]
#     # Keep split.csv referenced only as fallback if query ever returned empty.
#     if not test_ids and SPLIT_CSV_PATH.exists():
#         _ = pd.read_csv(SPLIT_CSV_PATH, nrows=1)
#     return flat_df, lines_df, test_ids


# # ---------------------------------------------------------------------------
# # Helpers for form defaults, sample loading, and validation
# # ---------------------------------------------------------------------------

# def empty_line_item_df() -> pd.DataFrame:
#     return pd.DataFrame(
#         [
#             {
#                 "line_no": "1",
#                 "hs_code": "",
#                 "description": "",
#                 "qty": "0",
#                 "unit": "DOZ",
#                 "unit_price": "0",
#                 "line_total": "0",
#             }
#         ],
#         columns=LINE_ITEM_COLS,
#     )


# def init_form_state() -> None:
#     # Streamlit reruns the script on every click, so normal variables reset.
#     # st.session_state is a per-user dict that keeps login and form values alive.
#     for col in FORM_CONTENT_COLS:
#         if col == "n_lines":
#             continue
#         key = f"field_{col}"
#         if key not in st.session_state:
#             st.session_state[key] = ""
#     if "inv_lines_df" not in st.session_state:
#         st.session_state["inv_lines_df"] = empty_line_item_df()
#     if "ord_lines_df" not in st.session_state:
#         st.session_state["ord_lines_df"] = empty_line_item_df()
#     if "draft_source_id" not in st.session_state:
#         st.session_state["draft_source_id"] = None
#     if "draft_exclude_self" not in st.session_state:
#         st.session_state["draft_exclude_self"] = False
#     if "selected_ids" not in st.session_state:
#         st.session_state["selected_ids"] = set()
#     if "active_invoice_id" not in st.session_state:
#         st.session_state["active_invoice_id"] = None


# def fill_form_from_csv(mode: str) -> None:
#     flat_df, lines_df, test_ids = load_sample_tables()
#     if mode == "test":
#         sid = random.choice(test_ids)
#         row = flat_df.loc[flat_df["submission_id"] == sid].iloc[0]
#         st.session_state["draft_exclude_self"] = True
#     else:
#         row = flat_df.sample(n=1).iloc[0]
#         sid = str(row["submission_id"])
#         st.session_state["draft_exclude_self"] = False

#     st.session_state["draft_source_id"] = sid
#     for col in FORM_CONTENT_COLS:
#         if col == "n_lines":
#             continue
#         st.session_state[f"field_{col}"] = str(row.get(col, ""))

#     inv_lines = lines_df.loc[
#         (lines_df["submission_id"] == sid) & (lines_df["doc_type"] == "invoice"),
#         LINE_ITEM_COLS,
#     ].copy()
#     order_no = str(row.get("order_no", ""))
#     ord_lines = lines_df.loc[
#         (lines_df["doc_id"] == order_no) & (lines_df["doc_type"] == "order"),
#         LINE_ITEM_COLS,
#     ].copy()

#     st.session_state["inv_lines_df"] = inv_lines.reset_index(drop=True) if not inv_lines.empty else empty_line_item_df()
#     st.session_state["ord_lines_df"] = ord_lines.reset_index(drop=True) if not ord_lines.empty else empty_line_item_df()
#     # Bump editor key so Streamlit displays the newly loaded table rows.
#     st.session_state["editor_version"] = st.session_state.get("editor_version", 0) + 1


# def collect_form_payload(bank_id: str) -> tuple[dict[str, str], list[dict[str, str]]]:
#     inv_df = st.session_state["inv_lines_df"].fillna("").astype(str)
#     ord_df = st.session_state["ord_lines_df"].fillna("").astype(str)

#     inv_rows = [
#         r for r in inv_df.to_dict(orient="records")
#         if any(str(v).strip() for k, v in r.items() if k != "line_no")
#     ]
#     ord_rows = [
#         r for r in ord_df.to_dict(orient="records")
#         if any(str(v).strip() for k, v in r.items() if k != "line_no")
#     ]

#     flat_row = dict(EXTRA_FLAT_DEFAULTS)
#     flat_row["submitted_bank_id"] = bank_id
#     flat_row["submission_date"] = date.today().isoformat()
#     for col in FORM_CONTENT_COLS:
#         if col == "n_lines":
#             continue
#         flat_row[col] = str(st.session_state.get(f"field_{col}", "")).strip()
#     flat_row["n_lines"] = str(max(len(inv_rows), 1))

#     order_no = flat_row.get("order_no", "")
#     line_items: list[dict[str, str]] = []
#     for idx, r in enumerate(inv_rows, start=1):
#         item = {col: str(r.get(col, "")).strip() for col in LINE_ITEM_COLS}
#         item["line_no"] = item["line_no"] or str(idx)
#         item["doc_type"] = "invoice"
#         item["doc_id"] = flat_row.get("invoice_no", "")
#         line_items.append(item)
#     for idx, r in enumerate(ord_rows, start=1):
#         item = {col: str(r.get(col, "")).strip() for col in LINE_ITEM_COLS}
#         item["line_no"] = item["line_no"] or str(idx)
#         item["doc_type"] = "order"
#         item["doc_id"] = order_no
#         item["submission_id"] = ""
#         line_items.append(item)

#     return flat_row, line_items


# def find_mismatches(feat: dict[str, Any]) -> list[dict[str, Any]]:
#     checks = [
#         ("Invoice No Match (PL & GD)", feat.get("invoice_no_match") == 1, feat.get("invoice_no_match")),
#         ("Order No Match", feat.get("order_no_match") == 1, feat.get("order_no_match")),
#         ("Total Value Diff (INV - GD)", abs(float(feat.get("total_value_diff") or 0)) < 0.01, feat.get("total_value_diff")),
#         ("Quantity Diff (INV - GD)", abs(float(feat.get("qty_diff") or 0)) < 0.01, feat.get("qty_diff")),
#         ("Weight Diff vs PL", abs(float(feat.get("weight_diff_pl") or 0)) < 0.01, feat.get("weight_diff_pl")),
#         ("Weight Diff vs BL", abs(float(feat.get("weight_diff_bl") or 0)) < 0.01, feat.get("weight_diff_bl")),
#         ("Weight Diff vs GD", abs(float(feat.get("weight_diff_decl") or 0)) < 0.01, feat.get("weight_diff_decl")),
#         ("Seller Match (INV vs PO)", feat.get("seller_match") == 1, feat.get("seller_match")),
#         ("Seller Min Similarity", float(feat.get("seller_sim_min") or 0) >= 0.99, round(float(feat.get("seller_sim_min") or 0), 3)),
#         ("Buyer Match (INV vs PO)", feat.get("buyer_match") == 1, feat.get("buyer_match")),
#         ("Buyer Min Similarity", float(feat.get("buyer_sim_min") or 0) >= 0.99, round(float(feat.get("buyer_sim_min") or 0), 3)),
#         ("Consignee Match (BL & GD)", feat.get("consignee_match") == 1, feat.get("consignee_match")),
#         ("Date Order Valid", feat.get("date_order_valid") == 1, feat.get("date_order_valid")),
#         ("Currency Match", feat.get("currency_match") == 1, feat.get("currency_match")),
#         ("Incoterm Match", feat.get("incoterm_match") == 1, feat.get("incoterm_match")),
#         ("Payment Term Match", feat.get("payment_term_match") == 1, feat.get("payment_term_match")),
#         ("Port of Loading Match", feat.get("port_match") == 1, feat.get("port_match")),
#         ("Destination Port Match", feat.get("destination_match") == 1, feat.get("destination_match")),
#         ("Max Line Price Rel Diff", abs(float(feat.get("max_abs_price_rel") or 0)) < 0.001, round(float(feat.get("max_abs_price_rel") or 0), 4)),
#         ("Max Line Qty Rel Diff", abs(float(feat.get("max_abs_qty_rel") or 0)) < 0.001, round(float(feat.get("max_abs_qty_rel") or 0), 4)),
#         ("HS Code Mismatch Lines", float(feat.get("hs_code_mismatch_lines") or 0) == 0, feat.get("hs_code_mismatch_lines")),
#         ("Description Mismatch Lines", float(feat.get("desc_mismatch_lines") or 0) == 0, feat.get("desc_mismatch_lines")),
#         ("Line Calc Error Max", abs(float(feat.get("line_calc_err_max") or 0)) < 0.05, round(float(feat.get("line_calc_err_max") or 0), 4)),
#         ("Line Count Diff", float(feat.get("n_lines_diff") or 0) == 0, feat.get("n_lines_diff")),
#         ("Total vs Line Sum Diff", abs(float(feat.get("total_vs_lines_diff") or 0)) < 0.05, round(float(feat.get("total_vs_lines_diff") or 0), 4)),
#     ]
#     rows = []
#     for label, ok, value in checks:
#         rows.append(
#             {
#                 "Check": label,
#                 "Status": "OK" if ok else "MISMATCH",
#                 "Value": "N/A" if pd.isna(value) else str(value),
#             }
#         )
#     return rows


# def run_validation_for_ids(submission_ids: list[str]) -> None:
#     bundle = load_model_bundle()
#     normalizer = load_normalizer()
#     dup_index = load_duplicate_index()
#     all_rows = list_invoices()
#     rows_by_id = {r["submission_id"]: r for r in all_rows}

#     estimator = bundle["estimator"]
#     classifier = estimator.named_steps["model"]
#     features = bundle["features"]
#     threshold = float(bundle["threshold"])
#     explainer = bundle["explainer"]
#     pos_idx = int(np.flatnonzero(classifier.classes_ == 1)[0])

#     # Build list of non-rejected dashboard invoices for duplicate comparison.
#     dashboard_candidates = [
#         {"submission_id": r["submission_id"], "flat_row": json.loads(r["flat_json"])}
#         for r in all_rows
#         if r["status"] != "Rejected"
#     ]

#     for sid in submission_ids:
#         rec = rows_by_id.get(sid)
#         if rec is None:
#             continue
#         flat_dict = json.loads(rec["flat_json"])
#         flat_dict["submission_id"] = sid
#         line_list = json.loads(rec["line_items_json"])
#         for item in line_list:
#             if item.get("doc_type") == "invoice":
#                 item["submission_id"] = sid
#             else:
#                 item["submission_id"] = ""

#         flat_df = pd.DataFrame([flat_dict])
#         for col in EXTRA_FLAT_DEFAULTS:
#             if col not in flat_df.columns:
#                 flat_df[col] = ""
#         lines_df = pd.DataFrame(line_list)
#         if lines_df.empty:
#             lines_df = pd.DataFrame(columns=["submission_id", "doc_type", "doc_id", *LINE_ITEM_COLS])

#         _, _, feat_df = build_validation_features(flat_df, lines_df, normalizer)
#         x_raw = feat_df[features]
#         x_imp = estimator.named_steps["imputer"].transform(x_raw)
#         prob = float(estimator.predict_proba(x_raw)[0, pos_idx])
#         pred_label = "altered" if prob >= threshold else "not_altered"

#         raw_shap = explainer.shap_values(x_imp)
#         if isinstance(raw_shap, list):
#             shap_row = np.asarray(raw_shap[pos_idx])[0]
#         else:
#             arr = np.asarray(raw_shap)
#             shap_row = arr[0, :, pos_idx] if arr.ndim == 3 else arr[0]

#         exp_vals = np.asarray(explainer.expected_value).reshape(-1)
#         base_val = float(exp_vals[0] if exp_vals.size == 1 else exp_vals[pos_idx])

#         top_idx = np.argsort(np.abs(shap_row))[-5:][::-1]
#         top_shap = []
#         for idx in top_idx:
#             fname = features[int(idx)]
#             fval = x_raw.iloc[0][fname]
#             sval = float(shap_row[idx])
#             top_shap.append(
#                 {
#                     "feature": fname,
#                     "value": None if pd.isna(fval) else float(fval),
#                     "shap_value": sval,
#                     "effect": (
#                         "toward_altered"
#                         if sval > 0
#                         else "toward_not_altered"
#                         if sval < 0
#                         else "neutral"
#                     ),
#                 }
#             )

#         feat_dict = {
#             fname: (None if pd.isna(x_raw.iloc[0][fname]) else float(x_raw.iloc[0][fname]))
#             for fname in features
#         }
#         mismatches = find_mismatches(feat_dict)

#         exclude_ids: set[str] = set()
#         if rec.get("exclude_self_from_dup") and rec.get("source_submission_id"):
#             exclude_ids.add(str(rec["source_submission_id"]))

#         dup_result = dup_index.check(
#             flat_row=flat_dict,
#             current_id=sid,
#             dashboard_candidates=dashboard_candidates,
#             exclude_ids=exclude_ids,
#         )

#         save_validation_result(
#             sid,
#             {
#                 "predicted_label": pred_label,
#                 "probability": prob,
#                 "threshold": threshold,
#                 **dup_result,
#                 "mismatches": mismatches,
#                 "shap_base_value": base_val,
#                 "shap_values": [float(v) for v in shap_row],
#                 "top_shap": top_shap,
#                 "features": feat_dict,
#             },
#         )


# def build_export_csv(invoices: list[dict[str, Any]]) -> bytes:
#     rows = []
#     for rec in invoices:
#         if rec.get("predicted_label") is None:
#             continue
#         top_shap = json.loads(rec["top_shap_json"]) if rec.get("top_shap_json") else []
#         reasons = "; ".join(
#             f"{item['feature']}={item['value']} ({item['shap_value']:+.3f} {item['effect']})"
#             for item in top_shap
#         )
#         rows.append(
#             {
#                 "submission_id": rec["submission_id"],
#                 "status": rec["status"],
#                 "predicted_label": rec["predicted_label"],
#                 "predicted_probability": round(float(rec["probability"]), 4),
#                 "threshold": round(float(rec["threshold"]), 4),
#                 "possible_duplicate": bool(rec["is_duplicate"]),
#                 "duplicate_match_id": rec.get("duplicate_match_id") or "",
#                 "duplicate_similarity": rec.get("duplicate_similarity") or 0.0,
#                 "duplicate_type": rec.get("duplicate_type") or "",
#                 "top_5_shap_reasons": reasons,
#             }
#         )
#     return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


# # ---------------------------------------------------------------------------
# # Plotting helpers (matplotlib + shap)
# # ---------------------------------------------------------------------------

# def plot_local_waterfall(rec: dict[str, Any], features: list[str]):
#     shap_vals = np.asarray(json.loads(rec["shap_values_json"]), dtype=float)
#     base_val = float(rec["shap_base_value"])
#     feat_dict = json.loads(rec["features_json"])
#     data_vals = np.asarray(
#         [np.nan if feat_dict.get(f) is None else float(feat_dict[f]) for f in features],
#         dtype=float,
#     )
#     explanation = shap.Explanation(
#         values=shap_vals,
#         base_values=base_val,
#         data=data_vals,
#         feature_names=features,
#     )
#     fig = plt.figure(figsize=(7.5, 4.8))
#     shap.plots.waterfall(explanation, max_display=10, show=False)
#     plt.tight_layout()
#     return fig


# def plot_global_bar(bundle: dict[str, Any]):
#     shap_vals = bundle["global_shap_values"]
#     features = bundle["features"]
#     mean_abs = np.abs(shap_vals).mean(axis=0)
#     order = np.argsort(mean_abs)[-15:]
#     fig, ax = plt.subplots(figsize=(7.5, 4.6))
#     ax.barh([features[i] for i in order], mean_abs[order], color="#2b6cb0")
#     ax.set_xlabel("Mean |SHAP value| (impact on altered risk)")
#     ax.set_title("Global Feature Importance (Train/Val Sample)")
#     plt.tight_layout()
#     return fig


# def plot_global_beeswarm(bundle: dict[str, Any]):
#     explanation = shap.Explanation(
#         values=bundle["global_shap_values"],
#         base_values=bundle["global_shap_base_value"],
#         data=bundle["global_shap_data"],
#         feature_names=bundle["features"],
#     )
#     fig = plt.figure(figsize=(7.5, 4.8))
#     shap.plots.beeswarm(explanation, max_display=15, show=False)
#     plt.tight_layout()
#     return fig


# # ---------------------------------------------------------------------------
# # UI Screens
# # ---------------------------------------------------------------------------

# def _clear_bank_view_state() -> None:
#     st.session_state.pop("active_invoice_id", None)
#     st.session_state.pop("select_all_box", None)
#     st.session_state.pop("draft_source_id", None)
#     st.session_state.pop("draft_exclude_self", None)
#     for key in [k for k in st.session_state if k.startswith("chk_")]:
#         st.session_state.pop(key, None)


# def render_login() -> None:
#     l1, l2 = st.columns([0.9, 6.1], vertical_alignment="center")
#     with l1:
#         if LOGO_PATH.exists():
#             st.image(str(LOGO_PATH), width=76)
#     with l2:
#         st.title("ARVE Trade Finance Portal")
#         st.caption("Bank Officer Login")
#     st.divider()
#     col_form, _ = st.columns([1.4, 2.0])
#     with col_form:
#         banks = load_banks()
#         labels = [label for _, label in banks]
#         selected = st.selectbox("Bank ID", labels)
#         if st.button("Login", type="primary"):
#             _clear_bank_view_state()
#             st.session_state["bank_id"] = selected.split(" - ", 1)[0]
#             st.rerun()


# def render_dashboard() -> None:
#     init_db()
#     init_form_state()
#     bundle = load_model_bundle()
#     bank_id = st.session_state["bank_id"]

#     # Header bar with logo on top left
#     h_logo, h_title, h_out = st.columns([0.75, 4.5, 0.9], vertical_alignment="center")
#     with h_logo:
#         if LOGO_PATH.exists():
#             st.image(str(LOGO_PATH), width=64)
#     with h_title:
#         st.title("ARVE Trade Finance Portal")
#         st.caption(f"Bank: **{bank_id}** | Model: {bundle['model_name']} (Threshold: {bundle['threshold']:.3f})")
#     with h_out:
#         if st.button("Logout", use_container_width=True):
#             st.session_state.pop("bank_id", None)
#             _clear_bank_view_state()
#             st.rerun()
#     st.divider()

#     left_col, right_col = st.columns([1.05, 1.15], gap="large")

#     # ---------------- LEFT COLUMN: Entry form + Invoice cards ----------------
#     with left_col:
#         st.subheader("1. Enter Invoice")
#         b1, b2 = st.columns(2)
#         with b1:
#             if st.button("Fill sample", use_container_width=True):
#                 fill_form_from_csv("test")
#                 st.rerun()
#         with b2:
#             if st.button("Duplicate sample", use_container_width=True):
#                 fill_form_from_csv("any")
#                 st.rerun()

#         if st.session_state.get("draft_source_id"):
#             note = (
#                 "Sample loaded (self-row excluded from duplicate check)."
#                 if st.session_state.get("draft_exclude_self")
#                 else "Duplicate sample loaded."
#             )
#             st.caption(note)

#         for idx, (section_name, fields) in enumerate(FORM_SECTIONS.items()):
#             with st.expander(section_name, expanded=(idx == 0)):
#                 cols = st.columns(2)
#                 for f_idx, (col_name, label) in enumerate(fields):
#                     with cols[f_idx % 2]:
#                         st.text_input(label, key=f"field_{col_name}")

#         ed_ver = st.session_state.get("editor_version", 0)
#         with st.expander("Line Items (Invoice & Order)", expanded=False):
#             st.caption("Invoice Line Items")
#             edited_inv = st.data_editor(
#                 st.session_state["inv_lines_df"],
#                 num_rows="dynamic",
#                 use_container_width=True,
#                 key=f"inv_editor_{ed_ver}",
#             )
#             st.session_state["inv_lines_df"] = edited_inv

#             st.caption("Order (PO) Line Items")
#             edited_ord = st.data_editor(
#                 st.session_state["ord_lines_df"],
#                 num_rows="dynamic",
#                 use_container_width=True,
#                 key=f"ord_editor_{ed_ver}",
#             )
#             st.session_state["ord_lines_df"] = edited_ord

#         if st.button("Add invoice", type="primary", use_container_width=True):
#             flat_row, line_items = collect_form_payload(bank_id)
#             if not flat_row.get("invoice_no") or not flat_row.get("seller") or not flat_row.get("buyer"):
#                 st.warning("Please enter at least Invoice No, Seller, and Buyer.")
#             else:
#                 new_id = add_invoice(
#                     bank_id=bank_id,
#                     flat_row=flat_row,
#                     line_items=line_items,
#                     source_submission_id=st.session_state.get("draft_source_id"),
#                     exclude_self_from_dup=bool(st.session_state.get("draft_exclude_self")),
#                 )
#                 st.session_state["active_invoice_id"] = new_id
#                 st.success(f"Added {new_id} (Pending).")
#                 st.rerun()

#         st.divider()
#         st.subheader("2. Added Invoices")
#         invoices = list_invoices(bank_id=bank_id, active_only=True)
#         if not invoices:
#             st.caption(f"No pending or validated invoices for {bank_id}.")
#         else:
#             all_ids = [r["submission_id"] for r in invoices]
#             select_all_key = "select_all_box"
#             prev_all = st.session_state.get(select_all_key, False)
#             select_all = st.checkbox("Select all", value=prev_all, key="select_all_widget")
#             if select_all != prev_all:
#                 st.session_state[select_all_key] = select_all
#                 for sid in all_ids:
#                     st.session_state[f"chk_{sid}"] = select_all

#             selected_ids: list[str] = []
#             for rec in invoices:
#                 sid = rec["submission_id"]
#                 if f"chk_{sid}" not in st.session_state:
#                     st.session_state[f"chk_{sid}"] = False
#                 with st.container(border=True):
#                     c_chk, c_info, c_btn = st.columns([0.45, 3.8, 1.35])
#                     with c_chk:
#                         checked = st.checkbox(" ", key=f"chk_{sid}", label_visibility="collapsed")
#                         if checked:
#                             selected_ids.append(sid)
#                     with c_info:
#                         st.markdown(
#                             f"**{sid}** &nbsp;·&nbsp; `{rec['status']}`  \n"
#                             f"{rec['seller']} → {rec['buyer']}  \n"
#                             f"**{rec['amount']} {rec['currency']}** &nbsp;·&nbsp; {rec['invoice_date']}"
#                         )
#                     with c_btn:
#                         if st.button("View", key=f"view_{sid}", use_container_width=True):
#                             st.session_state["active_invoice_id"] = sid
#                             st.rerun()

#             if st.button("Run validation", type="primary", use_container_width=True, disabled=not selected_ids):
#                 with st.spinner(f"Validating {len(selected_ids)} invoice(s)..."):
#                     run_validation_for_ids(selected_ids)
#                 if st.session_state.get("active_invoice_id") not in selected_ids:
#                     st.session_state["active_invoice_id"] = selected_ids[0]
#                 st.success(f"Validated {len(selected_ids)} invoice(s).")
#                 st.rerun()

#             csv_bytes = build_export_csv(invoices)
#             if csv_bytes.strip():
#                 st.download_button(
#                     "Download results CSV",
#                     data=csv_bytes,
#                     file_name="validation_results_export.csv",
#                     mime="text/csv",
#                     use_container_width=True,
#                 )

#     # ---------------- RIGHT COLUMN: Validation results ----------------
#     with right_col:
#         st.subheader("3. Validation Results")
#         active_id = st.session_state.get("active_invoice_id")
#         if not active_id:
#             st.caption("Click **View** on an invoice card to see results and make a decision.")
#             return

#         rec = get_invoice(active_id)
#         if rec is None or rec["bank_id"] != bank_id:
#             st.caption("Click **View** on an invoice card to see results and make a decision.")
#             return

#         has_validation = rec.get("predicted_label") is not None
#         st.markdown(f"### {rec['submission_id']} | Status: `{rec['status']}`")

#         # Approve stays disabled until validation has run. Reject stays enabled.
#         # Once decided, the invoice moves to Approved/Rejected storage and leaves the queue.
#         d1, d2 = st.columns(2)
#         with d1:
#             if st.button("Approve", type="primary", disabled=not has_validation, use_container_width=True):
#                 set_officer_decision(active_id, "Approved", bank_id)
#                 st.session_state.pop("active_invoice_id", None)
#                 st.session_state.pop(f"chk_{active_id}", None)
#                 st.rerun()
#         with d2:
#             if st.button("Reject", use_container_width=True):
#                 set_officer_decision(active_id, "Rejected", bank_id)
#                 st.session_state.pop("active_invoice_id", None)
#                 st.session_state.pop(f"chk_{active_id}", None)
#                 st.rerun()

#         if rec.get("decided_by_bank"):
#             st.caption(f"Last decision: **{rec['status']}** by {rec['decided_by_bank']} at {rec['decided_at']}")

#         if not has_validation:
#             st.info("Validation has not been run for this invoice yet. Select it and click **Run validation**.")
#             return

#         # Probability & label summary (compact cards so values never truncate)
#         prob = float(rec["probability"])
#         threshold = float(rec["threshold"])
#         label = rec["predicted_label"]
#         m1, m2, m3 = st.columns(3)
#         with m1:
#             with st.container(border=True):
#                 st.caption("Prediction")
#                 st.markdown(f"**{'Flagged' if label == 'altered' else 'Clean'}**")
#         with m2:
#             with st.container(border=True):
#                 st.caption("Probability")
#                 st.markdown(f"**{prob:.1%}**")
#         with m3:
#             with st.container(border=True):
#                 st.caption("Threshold")
#                 st.markdown(f"**{threshold:.1%}**")
#         st.progress(min(max(prob, 0.0), 1.0))

#         # Duplicate check panel
#         st.markdown("#### Duplicate Check")
#         if rec.get("is_duplicate"):
#             dup_msg = (
#                 f"**Possible duplicate** of `{rec['duplicate_match_id']}` "
#                 f"(similarity `{float(rec['duplicate_similarity']):.4f}`, "
#                 f"type: `{rec['duplicate_type']}`)"
#             )
#             if rec.get("bank_changed"):
#                 dup_msg += " · Bank changed"
#             st.warning(dup_msg)
#             if rec.get("diff_fields"):
#                 st.caption(f"Differing fields: `{rec['diff_fields']}`")
#         else:
#             st.success(f"No duplicate match found (best similarity: `{float(rec.get('duplicate_similarity', 0.0)):.4f}`).")

#         # Cross-document mismatches
#         st.markdown("#### Cross-Document Mismatches")
#         mismatches = json.loads(rec["mismatches_json"])
#         bad = [m for m in mismatches if m["Status"] == "MISMATCH"]
#         if bad:
#             st.dataframe(pd.DataFrame(bad), use_container_width=True, hide_index=True)
#         else:
#             st.success("All checked cross-document fields match.")
#         with st.expander("Show all cross-document checks"):
#             st.dataframe(pd.DataFrame(mismatches), use_container_width=True, hide_index=True)

#         # Top 5 SHAP reasons
#         st.markdown("#### Top 5 SHAP Reasons")
#         top_shap = json.loads(rec["top_shap_json"])
#         shap_rows = [
#             {
#                 "Feature": item["feature"],
#                 "Value": "N/A" if item["value"] is None else f"{item['value']:.4g}",
#                 "SHAP Impact": f"{item['shap_value']:+.4f}",
#                 "Direction": item["effect"],
#             }
#             for item in top_shap
#         ]
#         st.dataframe(pd.DataFrame(shap_rows), use_container_width=True, hide_index=True)

#         # SHAP Visualizations
#         st.markdown("#### SHAP Visualizations")
#         tab_wf, tab_bar, tab_bee = st.tabs(["Waterfall", "Importance", "Beeswarm"])
#         with tab_wf:
#             fig_wf = plot_local_waterfall(rec, bundle["features"])
#             st.pyplot(fig_wf, clear_figure=True)
#             plt.close(fig_wf)
#         with tab_bar:
#             fig_bar = plot_global_bar(bundle)
#             st.pyplot(fig_bar, clear_figure=True)
#             plt.close(fig_bar)
#         with tab_bee:
#             fig_bee = plot_global_beeswarm(bundle)
#             st.pyplot(fig_bee, clear_figure=True)
#             plt.close(fig_bee)


# def main() -> None:
#     st.set_page_config(page_title="ARVE Trade Finance Portal", layout="wide")
#     inject_banking_css()
#     if "bank_id" not in st.session_state:
#         render_login()
#     else:
#         render_dashboard()


# if __name__ == "__main__":
#     main()

"""ARVE Bank Officer Dashboard (Streamlit).

Run with:
    streamlit run app.py

Reuses arve.normalization, arve.validation_features, saved RF bundle,
and MinHash duplicate checking. Never modifies master.sqlite3 or shows labels.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import random
import sys
from typing import Any

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# SHAP measures how much each feature pushed a prediction toward altered or clean.
# We use it for both per-invoice waterfall plots and global importance charts.
import shap
import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arve.config import load_config
from arve.normalization import Normalizer
from arve.validation_features import build_validation_features
from dashboard.db import (
    add_invoice,
    get_invoice,
    init_db,
    list_invoices,
    save_validation_result,
    set_officer_decision,
)
from dashboard.duplicate_checker import DuplicateIndex
from dashboard.blockchain_bridge import chain_banks, chain_status, finance, repay
from dashboard.form_schema import (
    EXTRA_FLAT_DEFAULTS,
    FORM_CONTENT_COLS,
    FORM_SECTIONS,
    LINE_ITEM_COLS,
)

CONFIG_PATH = ROOT / "config.yaml"
DATA_DIR = ROOT / "data" / "seed_0"
DATABASE_PATH = DATA_DIR / "master.sqlite3"
CSV_DIR = DATA_DIR / "csv"
FLAT_CSV_PATH = CSV_DIR / "invoice_flat.csv"
LINE_ITEMS_CSV_PATH = CSV_DIR / "line_items.csv"
BANKS_CSV_PATH = CSV_DIR / "banks.csv"
SPLIT_CSV_PATH = CSV_DIR / "hidden" / "split.csv"
MODEL_BUNDLE_PATH = ROOT / "models" / "rf_validation_bundle.joblib"
LOGO_PATH = ROOT / "ARVE.jpg"


def inject_banking_css() -> None:
    st.markdown(
        """
        <style>
        html, body, [class*="css"] {
            font-size: 13px !important;
            color: #1E293B;
        }
        [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
            background-color: #EDEEEE !important;
        }
        .block-container {
            padding-top: 1.2rem !important;
            padding-bottom: 1.5rem !important;
            max-width: 1360px;
        }
        h1 { font-size: 1.35rem !important; font-weight: 700 !important; color: #0F3D75 !important; margin-bottom: 0.15rem !important; }
        h2 { font-size: 1.05rem !important; font-weight: 600 !important; color: #0F3D75 !important; margin-bottom: 0.4rem !important; }
        h3 { font-size: 0.95rem !important; font-weight: 600 !important; color: #0F3D75 !important; margin-bottom: 0.35rem !important; }
        h4 { font-size: 0.88rem !important; font-weight: 600 !important; color: #1E3A5F !important; margin-top: 0.6rem !important; margin-bottom: 0.3rem !important; }
        p, label, .stCaption, .stMarkdown { font-size: 13px !important; }
        .stButton > button {
            font-size: 12.5px !important;
            padding: 0.35rem 0.75rem !important;
            border-radius: 5px !important;
        }
        .stButton > button[kind="secondary"] {
            background-color: #FFFFFF !important;
            border-color: #CBD5E1 !important;
            color: #1E293B !important;
        }
        .stButton > button[kind="primary"] {
            background-color: #0F4C81 !important;
            border-color: #0F4C81 !important;
            color: #FFFFFF !important;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: #0B3A63 !important;
            border-color: #0B3A63 !important;
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #FFFFFF !important;
            border-color: #D5DCE6 !important;
            border-radius: 6px !important;
        }
        .stTextInput input {
            font-size: 12.5px !important;
            padding: 0.35rem 0.55rem !important;
            background-color: #FFFFFF !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Cached loaders (loaded once per app process, not on every button click)
# ---------------------------------------------------------------------------

@st.cache_resource
def load_banks() -> list[tuple[str, str]]:
    df = pd.read_csv(BANKS_CSV_PATH, dtype=str)
    return [(r["bank_id"], f"{r['bank_id']} - {r['name']} ({r['acronym']})") for _, r in df.iterrows()]


@st.cache_resource
def load_normalizer() -> Normalizer:
    config = load_config(CONFIG_PATH).data
    return Normalizer(config)


@st.cache_resource
def load_model_bundle() -> dict[str, Any]:
    if not MODEL_BUNDLE_PATH.exists():
        raise FileNotFoundError(
            f"Model bundle not found at {MODEL_BUNDLE_PATH}. Run: python dashboard/train_model.py"
        )
    bundle = joblib.load(MODEL_BUNDLE_PATH)
    classifier = bundle["estimator"].named_steps["model"]
    bundle["explainer"] = shap.TreeExplainer(classifier)
    return bundle


@st.cache_resource
def load_duplicate_index() -> DuplicateIndex:
    return DuplicateIndex(FLAT_CSV_PATH, DATABASE_PATH)


@st.cache_resource
def load_sample_tables() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    flat_df = pd.read_csv(FLAT_CSV_PATH, dtype=str).fillna("")
    lines_df = pd.read_csv(LINE_ITEMS_CSV_PATH, dtype=str).fillna("")

    # Read split.csv only in the backend to filter "Fill sample" to test rows.
    # Split names and labels are never shown anywhere in the UI.
    import sqlite3
    conn = sqlite3.connect(f"file:{DATABASE_PATH}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT s.submission_id
            FROM labels l
            JOIN invoices i ON i.invoice_id = l.invoice_id
            JOIN submissions s ON s.submission_id = i.submission_id
            WHERE l.split = 'test'
            """
        ).fetchall()
    finally:
        conn.close()
    test_ids = [str(r[0]) for r in rows if str(r[0]) in set(flat_df["submission_id"])]
    # Keep split.csv referenced only as fallback if query ever returned empty.
    if not test_ids and SPLIT_CSV_PATH.exists():
        _ = pd.read_csv(SPLIT_CSV_PATH, nrows=1)
    return flat_df, lines_df, test_ids


# ---------------------------------------------------------------------------
# Helpers for form defaults, sample loading, and validation
# ---------------------------------------------------------------------------

def empty_line_item_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "line_no": "1",
                "hs_code": "",
                "description": "",
                "qty": "0",
                "unit": "DOZ",
                "unit_price": "0",
                "line_total": "0",
            }
        ],
        columns=LINE_ITEM_COLS,
    )


def init_form_state() -> None:
    # Streamlit reruns the script on every click, so normal variables reset.
    # st.session_state is a per-user dict that keeps login and form values alive.
    for col in FORM_CONTENT_COLS:
        if col == "n_lines":
            continue
        key = f"field_{col}"
        if key not in st.session_state:
            st.session_state[key] = ""
    if "inv_lines_df" not in st.session_state:
        st.session_state["inv_lines_df"] = empty_line_item_df()
    if "ord_lines_df" not in st.session_state:
        st.session_state["ord_lines_df"] = empty_line_item_df()
    if "draft_source_id" not in st.session_state:
        st.session_state["draft_source_id"] = None
    if "draft_exclude_self" not in st.session_state:
        st.session_state["draft_exclude_self"] = False
    if "selected_ids" not in st.session_state:
        st.session_state["selected_ids"] = set()
    if "active_invoice_id" not in st.session_state:
        st.session_state["active_invoice_id"] = None


def fill_form_from_csv(mode: str) -> None:
    flat_df, lines_df, test_ids = load_sample_tables()
    if mode == "test":
        sid = random.choice(test_ids)
        row = flat_df.loc[flat_df["submission_id"] == sid].iloc[0]
        st.session_state["draft_exclude_self"] = True
    else:
        row = flat_df.sample(n=1).iloc[0]
        sid = str(row["submission_id"])
        st.session_state["draft_exclude_self"] = False

    st.session_state["draft_source_id"] = sid
    for col in FORM_CONTENT_COLS:
        if col == "n_lines":
            continue
        st.session_state[f"field_{col}"] = str(row.get(col, ""))

    inv_lines = lines_df.loc[
        (lines_df["submission_id"] == sid) & (lines_df["doc_type"] == "invoice"),
        LINE_ITEM_COLS,
    ].copy()
    order_no = str(row.get("order_no", ""))
    ord_lines = lines_df.loc[
        (lines_df["doc_id"] == order_no) & (lines_df["doc_type"] == "order"),
        LINE_ITEM_COLS,
    ].copy()

    st.session_state["inv_lines_df"] = inv_lines.reset_index(drop=True) if not inv_lines.empty else empty_line_item_df()
    st.session_state["ord_lines_df"] = ord_lines.reset_index(drop=True) if not ord_lines.empty else empty_line_item_df()
    # Bump editor key so Streamlit displays the newly loaded table rows.
    st.session_state["editor_version"] = st.session_state.get("editor_version", 0) + 1


def collect_form_payload(bank_id: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    inv_df = st.session_state["inv_lines_df"].fillna("").astype(str)
    ord_df = st.session_state["ord_lines_df"].fillna("").astype(str)

    inv_rows = [
        r for r in inv_df.to_dict(orient="records")
        if any(str(v).strip() for k, v in r.items() if k != "line_no")
    ]
    ord_rows = [
        r for r in ord_df.to_dict(orient="records")
        if any(str(v).strip() for k, v in r.items() if k != "line_no")
    ]

    flat_row = dict(EXTRA_FLAT_DEFAULTS)
    flat_row["submitted_bank_id"] = bank_id
    flat_row["submission_date"] = date.today().isoformat()
    for col in FORM_CONTENT_COLS:
        if col == "n_lines":
            continue
        flat_row[col] = str(st.session_state.get(f"field_{col}", "")).strip()
    flat_row["n_lines"] = str(max(len(inv_rows), 1))

    order_no = flat_row.get("order_no", "")
    line_items: list[dict[str, str]] = []
    for idx, r in enumerate(inv_rows, start=1):
        item = {col: str(r.get(col, "")).strip() for col in LINE_ITEM_COLS}
        item["line_no"] = item["line_no"] or str(idx)
        item["doc_type"] = "invoice"
        item["doc_id"] = flat_row.get("invoice_no", "")
        line_items.append(item)
    for idx, r in enumerate(ord_rows, start=1):
        item = {col: str(r.get(col, "")).strip() for col in LINE_ITEM_COLS}
        item["line_no"] = item["line_no"] or str(idx)
        item["doc_type"] = "order"
        item["doc_id"] = order_no
        item["submission_id"] = ""
        line_items.append(item)

    return flat_row, line_items


def find_mismatches(feat: dict[str, Any]) -> list[dict[str, Any]]:
    checks = [
        ("Invoice No Match (PL & GD)", feat.get("invoice_no_match") == 1, feat.get("invoice_no_match")),
        ("Order No Match", feat.get("order_no_match") == 1, feat.get("order_no_match")),
        ("Total Value Diff (INV - GD)", abs(float(feat.get("total_value_diff") or 0)) < 0.01, feat.get("total_value_diff")),
        ("Quantity Diff (INV - GD)", abs(float(feat.get("qty_diff") or 0)) < 0.01, feat.get("qty_diff")),
        ("Weight Diff vs PL", abs(float(feat.get("weight_diff_pl") or 0)) < 0.01, feat.get("weight_diff_pl")),
        ("Weight Diff vs BL", abs(float(feat.get("weight_diff_bl") or 0)) < 0.01, feat.get("weight_diff_bl")),
        ("Weight Diff vs GD", abs(float(feat.get("weight_diff_decl") or 0)) < 0.01, feat.get("weight_diff_decl")),
        ("Seller Match (INV vs PO)", feat.get("seller_match") == 1, feat.get("seller_match")),
        ("Seller Min Similarity", float(feat.get("seller_sim_min") or 0) >= 0.99, round(float(feat.get("seller_sim_min") or 0), 3)),
        ("Buyer Match (INV vs PO)", feat.get("buyer_match") == 1, feat.get("buyer_match")),
        ("Buyer Min Similarity", float(feat.get("buyer_sim_min") or 0) >= 0.99, round(float(feat.get("buyer_sim_min") or 0), 3)),
        ("Consignee Match (BL & GD)", feat.get("consignee_match") == 1, feat.get("consignee_match")),
        ("Date Order Valid", feat.get("date_order_valid") == 1, feat.get("date_order_valid")),
        ("Currency Match", feat.get("currency_match") == 1, feat.get("currency_match")),
        ("Incoterm Match", feat.get("incoterm_match") == 1, feat.get("incoterm_match")),
        ("Payment Term Match", feat.get("payment_term_match") == 1, feat.get("payment_term_match")),
        ("Port of Loading Match", feat.get("port_match") == 1, feat.get("port_match")),
        ("Destination Port Match", feat.get("destination_match") == 1, feat.get("destination_match")),
        ("Max Line Price Rel Diff", abs(float(feat.get("max_abs_price_rel") or 0)) < 0.001, round(float(feat.get("max_abs_price_rel") or 0), 4)),
        ("Max Line Qty Rel Diff", abs(float(feat.get("max_abs_qty_rel") or 0)) < 0.001, round(float(feat.get("max_abs_qty_rel") or 0), 4)),
        ("HS Code Mismatch Lines", float(feat.get("hs_code_mismatch_lines") or 0) == 0, feat.get("hs_code_mismatch_lines")),
        ("Description Mismatch Lines", float(feat.get("desc_mismatch_lines") or 0) == 0, feat.get("desc_mismatch_lines")),
        ("Line Calc Error Max", abs(float(feat.get("line_calc_err_max") or 0)) < 0.05, round(float(feat.get("line_calc_err_max") or 0), 4)),
        ("Line Count Diff", float(feat.get("n_lines_diff") or 0) == 0, feat.get("n_lines_diff")),
        ("Total vs Line Sum Diff", abs(float(feat.get("total_vs_lines_diff") or 0)) < 0.05, round(float(feat.get("total_vs_lines_diff") or 0), 4)),
    ]
    rows = []
    for label, ok, value in checks:
        rows.append(
            {
                "Check": label,
                "Status": "OK" if ok else "MISMATCH",
                "Value": "N/A" if pd.isna(value) else str(value),
            }
        )
    return rows


def run_validation_for_ids(submission_ids: list[str]) -> None:
    bundle = load_model_bundle()
    normalizer = load_normalizer()
    dup_index = load_duplicate_index()
    all_rows = list_invoices()
    rows_by_id = {r["submission_id"]: r for r in all_rows}

    estimator = bundle["estimator"]
    classifier = estimator.named_steps["model"]
    features = bundle["features"]
    threshold = float(bundle["threshold"])
    explainer = bundle["explainer"]
    pos_idx = int(np.flatnonzero(classifier.classes_ == 1)[0])

    # Build list of non-rejected dashboard invoices for duplicate comparison.
    dashboard_candidates = [
        {"submission_id": r["submission_id"], "flat_row": json.loads(r["flat_json"])}
        for r in all_rows
        if r["status"] != "Rejected"
    ]

    for sid in submission_ids:
        rec = rows_by_id.get(sid)
        if rec is None:
            continue
        flat_dict = json.loads(rec["flat_json"])
        flat_dict["submission_id"] = sid
        line_list = json.loads(rec["line_items_json"])
        for item in line_list:
            if item.get("doc_type") == "invoice":
                item["submission_id"] = sid
            else:
                item["submission_id"] = ""

        flat_df = pd.DataFrame([flat_dict])
        for col in EXTRA_FLAT_DEFAULTS:
            if col not in flat_df.columns:
                flat_df[col] = ""
        lines_df = pd.DataFrame(line_list)
        if lines_df.empty:
            lines_df = pd.DataFrame(columns=["submission_id", "doc_type", "doc_id", *LINE_ITEM_COLS])

        _, _, feat_df = build_validation_features(flat_df, lines_df, normalizer)
        x_raw = feat_df[features]
        x_imp = estimator.named_steps["imputer"].transform(x_raw)
        prob = float(estimator.predict_proba(x_raw)[0, pos_idx])
        pred_label = "altered" if prob >= threshold else "not_altered"

        raw_shap = explainer.shap_values(x_imp)
        if isinstance(raw_shap, list):
            shap_row = np.asarray(raw_shap[pos_idx])[0]
        else:
            arr = np.asarray(raw_shap)
            shap_row = arr[0, :, pos_idx] if arr.ndim == 3 else arr[0]

        exp_vals = np.asarray(explainer.expected_value).reshape(-1)
        base_val = float(exp_vals[0] if exp_vals.size == 1 else exp_vals[pos_idx])

        top_idx = np.argsort(np.abs(shap_row))[-5:][::-1]
        top_shap = []
        for idx in top_idx:
            fname = features[int(idx)]
            fval = x_raw.iloc[0][fname]
            sval = float(shap_row[idx])
            top_shap.append(
                {
                    "feature": fname,
                    "value": None if pd.isna(fval) else float(fval),
                    "shap_value": sval,
                    "effect": (
                        "toward_altered"
                        if sval > 0
                        else "toward_not_altered"
                        if sval < 0
                        else "neutral"
                    ),
                }
            )

        feat_dict = {
            fname: (None if pd.isna(x_raw.iloc[0][fname]) else float(x_raw.iloc[0][fname]))
            for fname in features
        }
        mismatches = find_mismatches(feat_dict)

        exclude_ids: set[str] = set()
        if rec.get("exclude_self_from_dup") and rec.get("source_submission_id"):
            exclude_ids.add(str(rec["source_submission_id"]))

        dup_result = dup_index.check(
            flat_row=flat_dict,
            current_id=sid,
            dashboard_candidates=dashboard_candidates,
            exclude_ids=exclude_ids,
        )

        save_validation_result(
            sid,
            {
                "predicted_label": pred_label,
                "probability": prob,
                "threshold": threshold,
                **dup_result,
                "mismatches": mismatches,
                "shap_base_value": base_val,
                "shap_values": [float(v) for v in shap_row],
                "top_shap": top_shap,
                "features": feat_dict,
            },
        )


def build_export_csv(invoices: list[dict[str, Any]]) -> bytes:
    rows = []
    for rec in invoices:
        if rec.get("predicted_label") is None:
            continue
        top_shap = json.loads(rec["top_shap_json"]) if rec.get("top_shap_json") else []
        reasons = "; ".join(
            f"{item['feature']}={item['value']} ({item['shap_value']:+.3f} {item['effect']})"
            for item in top_shap
        )
        rows.append(
            {
                "submission_id": rec["submission_id"],
                "status": rec["status"],
                "predicted_label": rec["predicted_label"],
                "predicted_probability": round(float(rec["probability"]), 4),
                "threshold": round(float(rec["threshold"]), 4),
                "possible_duplicate": bool(rec["is_duplicate"]),
                "duplicate_match_id": rec.get("duplicate_match_id") or "",
                "duplicate_similarity": rec.get("duplicate_similarity") or 0.0,
                "duplicate_type": rec.get("duplicate_type") or "",
                "top_5_shap_reasons": reasons,
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


# ---------------------------------------------------------------------------
# Plotting helpers (matplotlib + shap)
# ---------------------------------------------------------------------------

def plot_local_waterfall(rec: dict[str, Any], features: list[str]):
    shap_vals = np.asarray(json.loads(rec["shap_values_json"]), dtype=float)
    base_val = float(rec["shap_base_value"])
    feat_dict = json.loads(rec["features_json"])
    data_vals = np.asarray(
        [np.nan if feat_dict.get(f) is None else float(feat_dict[f]) for f in features],
        dtype=float,
    )
    explanation = shap.Explanation(
        values=shap_vals,
        base_values=base_val,
        data=data_vals,
        feature_names=features,
    )
    fig = plt.figure(figsize=(7.5, 4.8))
    shap.plots.waterfall(explanation, max_display=10, show=False)
    plt.tight_layout()
    return fig


def plot_global_bar(bundle: dict[str, Any]):
    shap_vals = bundle["global_shap_values"]
    features = bundle["features"]
    mean_abs = np.abs(shap_vals).mean(axis=0)
    order = np.argsort(mean_abs)[-15:]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    ax.barh([features[i] for i in order], mean_abs[order], color="#2b6cb0")
    ax.set_xlabel("Mean |SHAP value| (impact on altered risk)")
    ax.set_title("Global Feature Importance (Train/Val Sample)")
    plt.tight_layout()
    return fig


def plot_global_beeswarm(bundle: dict[str, Any]):
    explanation = shap.Explanation(
        values=bundle["global_shap_values"],
        base_values=bundle["global_shap_base_value"],
        data=bundle["global_shap_data"],
        feature_names=bundle["features"],
    )
    fig = plt.figure(figsize=(7.5, 4.8))
    shap.plots.beeswarm(explanation, max_display=15, show=False)
    plt.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# UI Screens
# ---------------------------------------------------------------------------

def _clear_bank_view_state() -> None:
    st.session_state.pop("active_invoice_id", None)
    st.session_state.pop("select_all_box", None)
    st.session_state.pop("draft_source_id", None)
    st.session_state.pop("draft_exclude_self", None)
    for key in [k for k in st.session_state if k.startswith("chk_")]:
        st.session_state.pop(key, None)


def render_login() -> None:
    l1, l2 = st.columns([0.9, 6.1], vertical_alignment="center")
    with l1:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=76)
    with l2:
        st.title("ARVE Trade Finance Portal")
        st.caption("Bank Officer Login")
    st.divider()
    col_form, _ = st.columns([1.4, 2.0])
    with col_form:
        banks = load_banks()
        labels = [label for _, label in banks]
        selected = st.selectbox("Bank ID", labels)
        if st.button("Login", type="primary"):
            _clear_bank_view_state()
            st.session_state["bank_id"] = selected.split(" - ", 1)[0]
            st.rerun()


def render_blockchain_actions(rec: dict[str, Any], bank_id: str) -> None:
    """Show blockchain status and Finance/Repay actions for approved invoices."""
    submission_id = rec["submission_id"]
    invoice_bank_id = str(rec["bank_id"])
    msg_key = f"chain_msg_{submission_id}"

    st.markdown("#### Blockchain")

    # Result of the last Finance/Repay click (kept across st.rerun).
    if msg_key in st.session_state:
        kind, text = st.session_state.pop(msg_key)
        (st.success if kind == "ok" else st.error)(text)

    if invoice_bank_id != bank_id:
        st.error("You cannot manage another bank's invoice.")
        return
    if rec["status"] != "Approved":
        st.info("Only approved invoices can be financed.")
        return
    if invoice_bank_id not in chain_banks():
        st.warning(f"{invoice_bank_id} is not configured as a blockchain-enabled bank.")
        return

    live = chain_status(submission_id, invoice_bank_id)
    state = live.get("status", "UNAVAILABLE")

    if state == "UNAVAILABLE":
        st.error("Could not read the blockchain status.")
        if live.get("error"):
            st.caption(str(live["error"]))
        return

    st.markdown(f"**Blockchain status:** `{state}`")
    f1, f2 = st.columns(2)

    with f1:
        if st.button("Finance", key=f"finance_{submission_id}", type="primary",
                     use_container_width=True, disabled=state != "VERIFIED"):
            with st.spinner("Submitting finance transaction..."):
                result = finance(submission_id, invoice_bank_id)
            if result[1] == "FINANCED":
                st.session_state[msg_key] = ("ok", "Invoice financed on blockchain.")
            else:
                st.session_state[msg_key] = ("error", f"Finance failed: {result[2]}")
            st.rerun()

    with f2:
        if st.button("Repay", key=f"repay_{submission_id}",
                     use_container_width=True, disabled=state != "FINANCED"):
            with st.spinner("Submitting repayment transaction..."):
                result = repay(submission_id, invoice_bank_id)
            if result[1] == "REPAID":
                st.session_state[msg_key] = ("ok", "Invoice marked as repaid.")
            else:
                st.session_state[msg_key] = ("error", f"Repayment failed: {result[2]}")
            st.rerun()

    if state == "REPAID":
        st.success("This invoice has been repaid. No further action is allowed.")
    elif state == "FINANCED":
        st.info("Invoice is financed. Repay is now available.")
    elif state == "VERIFIED":
        st.info("Invoice is verified. Finance is now available.")
    elif state == "NOT_REGISTERED":
        st.warning("This approved invoice is not registered on blockchain yet.")
    elif state == "CANCELLED":
        st.warning("This invoice has been cancelled on blockchain.")


def render_dashboard() -> None:
    init_db()
    init_form_state()
    bundle = load_model_bundle()
    bank_id = st.session_state["bank_id"]

    # Header bar with logo on top left
    h_logo, h_title, h_out = st.columns([0.75, 4.5, 0.9], vertical_alignment="center")
    with h_logo:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=64)
    with h_title:
        st.title("ARVE Trade Finance Portal")
        st.caption(f"Bank: **{bank_id}** | Model: {bundle['model_name']} (Threshold: {bundle['threshold']:.3f})")
    with h_out:
        if st.button("Logout", use_container_width=True):
            st.session_state.pop("bank_id", None)
            _clear_bank_view_state()
            st.rerun()
    st.divider()

    left_col, right_col = st.columns([1.05, 1.15], gap="large")

    # ---------------- LEFT COLUMN: Entry form + Invoice cards ----------------
    with left_col:
        st.subheader("1. Enter Invoice")
        b1, b2 = st.columns(2)
        with b1:
            if st.button("Fill sample", use_container_width=True):
                fill_form_from_csv("test")
                st.rerun()
        with b2:
            if st.button("Duplicate sample", use_container_width=True):
                fill_form_from_csv("any")
                st.rerun()

        if st.session_state.get("draft_source_id"):
            note = (
                "Sample loaded (self-row excluded from duplicate check)."
                if st.session_state.get("draft_exclude_self")
                else "Duplicate sample loaded."
            )
            st.caption(note)

        for idx, (section_name, fields) in enumerate(FORM_SECTIONS.items()):
            with st.expander(section_name, expanded=(idx == 0)):
                cols = st.columns(2)
                for f_idx, (col_name, label) in enumerate(fields):
                    with cols[f_idx % 2]:
                        st.text_input(label, key=f"field_{col_name}")

        ed_ver = st.session_state.get("editor_version", 0)
        with st.expander("Line Items (Invoice & Order)", expanded=False):
            st.caption("Invoice Line Items")
            edited_inv = st.data_editor(
                st.session_state["inv_lines_df"],
                num_rows="dynamic",
                use_container_width=True,
                key=f"inv_editor_{ed_ver}",
            )
            st.session_state["inv_lines_df"] = edited_inv

            st.caption("Order (PO) Line Items")
            edited_ord = st.data_editor(
                st.session_state["ord_lines_df"],
                num_rows="dynamic",
                use_container_width=True,
                key=f"ord_editor_{ed_ver}",
            )
            st.session_state["ord_lines_df"] = edited_ord

        if st.button("Add invoice", type="primary", use_container_width=True):
            flat_row, line_items = collect_form_payload(bank_id)
            if not flat_row.get("invoice_no") or not flat_row.get("seller") or not flat_row.get("buyer"):
                st.warning("Please enter at least Invoice No, Seller, and Buyer.")
            else:
                new_id = add_invoice(
                    bank_id=bank_id,
                    flat_row=flat_row,
                    line_items=line_items,
                    source_submission_id=st.session_state.get("draft_source_id"),
                    exclude_self_from_dup=bool(st.session_state.get("draft_exclude_self")),
                )
                st.session_state["active_invoice_id"] = new_id
                st.success(f"Added {new_id} (Pending).")
                st.rerun()

        st.divider()
        st.subheader("2. Added Invoices")
        invoices = list_invoices(bank_id=bank_id, active_only=True)
        if not invoices:
            st.caption(f"No pending or validated invoices for {bank_id}.")
        else:
            all_ids = [r["submission_id"] for r in invoices]
            select_all_key = "select_all_box"
            prev_all = st.session_state.get(select_all_key, False)
            select_all = st.checkbox("Select all", value=prev_all, key="select_all_widget")
            if select_all != prev_all:
                st.session_state[select_all_key] = select_all
                for sid in all_ids:
                    st.session_state[f"chk_{sid}"] = select_all

            selected_ids: list[str] = []
            for rec in invoices:
                sid = rec["submission_id"]
                if f"chk_{sid}" not in st.session_state:
                    st.session_state[f"chk_{sid}"] = False
                with st.container(border=True):
                    c_chk, c_info, c_btn = st.columns([0.45, 3.8, 1.35])
                    with c_chk:
                        checked = st.checkbox(" ", key=f"chk_{sid}", label_visibility="collapsed")
                        if checked:
                            selected_ids.append(sid)
                    with c_info:
                        st.markdown(
                            f"**{sid}** &nbsp;·&nbsp; `{rec['status']}`  \n"
                            f"{rec['seller']} → {rec['buyer']}  \n"
                            f"**{rec['amount']} {rec['currency']}** &nbsp;·&nbsp; {rec['invoice_date']}"
                        )
                    with c_btn:
                        if st.button("View", key=f"view_{sid}", use_container_width=True):
                            st.session_state["active_invoice_id"] = sid
                            st.rerun()

            if st.button("Run validation", type="primary", use_container_width=True, disabled=not selected_ids):
                with st.spinner(f"Validating {len(selected_ids)} invoice(s)..."):
                    run_validation_for_ids(selected_ids)
                if st.session_state.get("active_invoice_id") not in selected_ids:
                    st.session_state["active_invoice_id"] = selected_ids[0]
                st.success(f"Validated {len(selected_ids)} invoice(s).")
                st.rerun()

            csv_bytes = build_export_csv(invoices)
            if csv_bytes.strip():
                st.download_button(
                    "Download results CSV",
                    data=csv_bytes,
                    file_name="validation_results_export.csv",
                    mime="text/csv",
                    use_container_width=True,
                )

        st.divider()
        st.subheader("3. Approved Invoices")
        approved_invoices = [
            r for r in list_invoices(bank_id=bank_id) if r["status"] == "Approved"
        ]
        if not approved_invoices:
            st.caption("No approved invoices available.")
        for item in approved_invoices:
            aid = item["submission_id"]
            with st.container(border=True):
                a_info, a_btn = st.columns([3.8, 1.35])
                with a_info:
                    st.markdown(
                        f"**{aid}** &nbsp;·&nbsp; `Approved`  \n"
                        f"{item['seller']} → {item['buyer']}  \n"
                        f"**{item['amount']} {item['currency']}**"
                    )
                with a_btn:
                    if st.button("View", key=f"approved_view_{aid}", use_container_width=True):
                        st.session_state["active_invoice_id"] = aid
                        st.rerun()

    # ---------------- RIGHT COLUMN: Validation results ----------------
    with right_col:
        st.subheader("4. Invoice Details")
        active_id = st.session_state.get("active_invoice_id")
        if not active_id:
            st.caption("Click **View** on an invoice card to see results and make a decision.")
            return

        rec = get_invoice(active_id)
        if rec is None or rec["bank_id"] != bank_id:
            st.caption("Click **View** on an invoice card to see results and make a decision.")
            return

        has_validation = rec.get("predicted_label") is not None
        st.markdown(f"### {rec['submission_id']} | Status: `{rec['status']}`")

        # Approve stays disabled until validation has run. Reject stays enabled.
        # Once decided, the invoice moves to Approved/Rejected storage and leaves the queue.
        if rec["status"] in ("Pending", "Validated"):
            d1, d2 = st.columns(2)
            with d1:
                if st.button("Approve", type="primary", disabled=not has_validation, use_container_width=True):
                    set_officer_decision(active_id, "Approved", bank_id)
                    st.session_state.pop("active_invoice_id", None)
                    st.session_state.pop(f"chk_{active_id}", None)
                    st.rerun()
            with d2:
                if st.button("Reject", use_container_width=True):
                    set_officer_decision(active_id, "Rejected", bank_id)
                    st.session_state.pop("active_invoice_id", None)
                    st.session_state.pop(f"chk_{active_id}", None)
                    st.rerun()
        else:
            st.caption(f"This invoice has already been {rec['status']}.")

        if rec.get("decided_by_bank"):
            st.caption(f"Last decision: **{rec['status']}** by {rec['decided_by_bank']} at {rec['decided_at']}")

        if rec["status"] == "Approved":
            render_blockchain_actions(rec, bank_id)
            st.divider()

        if not has_validation:
            st.info("Validation has not been run for this invoice yet. Select it and click **Run validation**.")
            return

        # Probability & label summary (compact cards so values never truncate)
        prob = float(rec["probability"])
        threshold = float(rec["threshold"])
        label = rec["predicted_label"]
        m1, m2, m3 = st.columns(3)
        with m1:
            with st.container(border=True):
                st.caption("Prediction")
                st.markdown(f"**{'Flagged' if label == 'altered' else 'Clean'}**")
        with m2:
            with st.container(border=True):
                st.caption("Probability")
                st.markdown(f"**{prob:.1%}**")
        with m3:
            with st.container(border=True):
                st.caption("Threshold")
                st.markdown(f"**{threshold:.1%}**")
        st.progress(min(max(prob, 0.0), 1.0))

        # Duplicate check panel
        st.markdown("#### Duplicate Check")
        if rec.get("is_duplicate"):
            dup_msg = (
                f"**Possible duplicate** of `{rec['duplicate_match_id']}` "
                f"(similarity `{float(rec['duplicate_similarity']):.4f}`, "
                f"type: `{rec['duplicate_type']}`)"
            )
            if rec.get("bank_changed"):
                dup_msg += " · Bank changed"
            st.warning(dup_msg)
            if rec.get("diff_fields"):
                st.caption(f"Differing fields: `{rec['diff_fields']}`")
        else:
            st.success(f"No duplicate match found (best similarity: `{float(rec.get('duplicate_similarity', 0.0)):.4f}`).")

        # Cross-document mismatches
        st.markdown("#### Cross-Document Mismatches")
        mismatches = json.loads(rec["mismatches_json"])
        bad = [m for m in mismatches if m["Status"] == "MISMATCH"]
        if bad:
            st.dataframe(pd.DataFrame(bad), use_container_width=True, hide_index=True)
        else:
            st.success("All checked cross-document fields match.")
        with st.expander("Show all cross-document checks"):
            st.dataframe(pd.DataFrame(mismatches), use_container_width=True, hide_index=True)

        # Top 5 SHAP reasons
        st.markdown("#### Top 5 SHAP Reasons")
        top_shap = json.loads(rec["top_shap_json"])
        shap_rows = [
            {
                "Feature": item["feature"],
                "Value": "N/A" if item["value"] is None else f"{item['value']:.4g}",
                "SHAP Impact": f"{item['shap_value']:+.4f}",
                "Direction": item["effect"],
            }
            for item in top_shap
        ]
        st.dataframe(pd.DataFrame(shap_rows), use_container_width=True, hide_index=True)

        # SHAP Visualizations
        st.markdown("#### SHAP Visualizations")
        tab_wf, tab_bar, tab_bee = st.tabs(["Waterfall", "Importance", "Beeswarm"])
        with tab_wf:
            fig_wf = plot_local_waterfall(rec, bundle["features"])
            st.pyplot(fig_wf, clear_figure=True)
            plt.close(fig_wf)
        with tab_bar:
            fig_bar = plot_global_bar(bundle)
            st.pyplot(fig_bar, clear_figure=True)
            plt.close(fig_bar)
        with tab_bee:
            fig_bee = plot_global_beeswarm(bundle)
            st.pyplot(fig_bee, clear_figure=True)
            plt.close(fig_bee)


def main() -> None:
    st.set_page_config(page_title="ARVE Trade Finance Portal", layout="wide")
    inject_banking_css()
    if "bank_id" not in st.session_state:
        render_login()
    else:
        render_dashboard()


if __name__ == "__main__":
    main()