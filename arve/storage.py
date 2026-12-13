"""SQLite persistence and deterministic CSV/JSON exports."""

import csv
from datetime import date, datetime
from decimal import Decimal
import json
from pathlib import Path
import sqlite3

from .normalization import Normalizer
from .schema import HIDDEN_EXPORTS, INVOICE_FLAT_COLUMNS, SCHEMA, VISIBLE_EXPORTS


def connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(connection):
    connection.executescript(SCHEMA)
    connection.commit()


def _sql_value(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def insert_rows(connection, table, rows):
    rows = list(rows)
    if not rows:
        return
    columns = list(rows[0])
    if any(set(row) != set(columns) for row in rows):
        raise ValueError(f"inconsistent columns for {table}")
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})"
    connection.executemany(sql, [[_sql_value(row[column]) for column in columns] for row in rows])


def set_metadata(connection, values):
    insert_rows(connection, "run_metadata", [{"key": key, "value": str(value)} for key, value in values.items()])


def _csv_value(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def write_csv(path, columns, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _csv_value(row[column]) for column in columns})


def _table_rows(connection, table, columns, order_by):
    sql = f"SELECT {', '.join(columns)} FROM {table} ORDER BY {order_by}"
    return [dict(row) for row in connection.execute(sql)]


def invoice_flat_rows(connection, splits=None):
    sql = """
        SELECT
          s.submission_id, s.submitted_bank_id, s.submission_date,
          i.invoice_no, i.invoice_date, i.seller, i.buyer,
          i.final_recipient_name, i.final_recipient_address, i.final_recipient_contact,
          i.order_no, i.po_date, i.incoterm, i.country_of_origin,
          i.port_of_loading, i.port_of_destination, i.total_value, i.payment_term,
          i.weight, i.reason_for_export, i.currency, i.number_of_goods,
          o.order_no AS order_order_no, o.order_date AS order_order_date,
          o.seller AS order_seller, o.buyer AS order_buyer,
          o.payment_due_date AS order_payment_due_date, o.lead_time_days AS order_lead_time_days,
          o.shipment_deadline AS order_shipment_deadline,
          o.minimum_order_quantity AS order_minimum_order_quantity,
          o.incoterm AS order_incoterm, o.payment_term AS order_payment_term,
          o.currency AS order_currency, o.lc_no AS order_lc_no,
          p.pl_no AS packing_pl_no, p.invoice_no AS packing_invoice_no,
          p.pl_date AS packing_pl_date, p.packages_count AS packing_packages_count,
          p.net_weight AS packing_net_weight, p.total_weight AS packing_total_weight,
          p.package_type AS packing_package_type, p.dimensions AS packing_dimensions,
          p.packaging_instructions AS packing_packaging_instructions,
          p.markings AS packing_markings, p.seller_reference AS packing_seller_reference,
          p.buyer_reference AS packing_buyer_reference,
          p.transporter_reference AS packing_transporter_reference,
          t.doc_kind AS transport_doc_kind, t.bl_no AS transport_bl_no,
          t.bl_date AS transport_bl_date, t.transport_mode AS transport_transport_mode,
          t.shipper AS transport_shipper, t.consignee AS transport_consignee,
          t.destination_country AS transport_destination_country,
          t.port_of_loading AS transport_port_of_loading,
          t.port_of_discharge AS transport_port_of_discharge,
          t.vessel_or_flight AS transport_vessel_or_flight,
          t.packages_count AS transport_packages_count,
          t.gross_weight AS transport_gross_weight, t.container_no AS transport_container_no,
          d.gd_no AS declaration_gd_no, d.gd_date AS declaration_gd_date,
          d.declaration_type AS declaration_declaration_type,
          d.transport_mode AS declaration_transport_mode, d.bl_no AS declaration_bl_no,
          d.bl_date AS declaration_bl_date, d.port_of_shipment AS declaration_port_of_shipment,
          d.destination_country AS declaration_destination_country,
          d.packages_count AS declaration_packages_count,
          d.package_type AS declaration_package_type, d.consignor AS declaration_consignor,
          d.consignee AS declaration_consignee, d.invoice_no AS declaration_invoice_no,
          d.gross_weight AS declaration_gross_weight,
          d.freight_value AS declaration_freight_value,
          d.insurance_value AS declaration_insurance_value,
          d.other_charges AS declaration_other_charges,
          d.total_qty AS declaration_total_qty, d.total_value AS declaration_total_value,
          d.fi_number AS declaration_fi_number,
          b.name AS instrument_bank_name, f.number AS instrument_number,
          f.issue_date AS instrument_issue_date, f.value AS instrument_value,
          f.quantity AS instrument_quantity, f.price AS instrument_price,
          f.validity AS instrument_validity, f.payment_mode AS instrument_payment_mode
        FROM submissions s
        JOIN invoices i ON i.submission_id = s.submission_id
        JOIN shipments sh ON sh.shipment_id = s.shipment_id
        JOIN orders o ON o.shipment_id = sh.shipment_id
        JOIN packing_lists p ON p.shipment_id = sh.shipment_id
        JOIN transport_docs t ON t.shipment_id = sh.shipment_id
        JOIN declarations d ON d.shipment_id = sh.shipment_id
        LEFT JOIN financial_instruments f ON f.shipment_id = sh.shipment_id
        LEFT JOIN banks b ON b.bank_id = f.bank_id
        ORDER BY s.submission_id
    """
    params = ()
    if splits is not None:
        splits = tuple(splits)
        if not splits:
            return []
        placeholders = ", ".join("?" for _ in splits)
        sql = sql.replace(
            "ORDER BY s.submission_id",
            (
                "WHERE EXISTS ("
                "SELECT 1 FROM labels l "
                "WHERE l.invoice_id = i.invoice_id "
                f"AND l.split IN ({placeholders})"
                ") ORDER BY s.submission_id"
            ),
        )
        params = splits

    quantities = {}
    counts = {}
    line_sql = (
        "SELECT submission_id, qty FROM line_items "
        "WHERE doc_type = 'invoice'"
    )
    line_params = ()
    if splits is not None:
        placeholders = ", ".join("?" for _ in splits)
        line_sql += (
            " AND submission_id IN ("
            "SELECT i.submission_id FROM invoices i "
            "JOIN labels l ON l.invoice_id = i.invoice_id "
            f"WHERE l.split IN ({placeholders})"
            ")"
        )
        line_params = splits
    line_sql += " ORDER BY submission_id, line_no"
    for row in connection.execute(line_sql, line_params):
        counts[row["submission_id"]] = counts.get(row["submission_id"], 0) + 1
        quantities[row["submission_id"]] = quantities.get(row["submission_id"], Decimal(0)) + Normalizer.quantity(row["qty"])
    result = []
    for raw in connection.execute(sql, params):
        row = dict(raw)
        submission_id = row["submission_id"]
        row["n_lines"] = counts.get(submission_id, 0)
        row["total_qty"] = quantities.get(submission_id, Decimal(0))
        result.append(row)
    return result


def line_items_for_splits(connection, splits):
    splits = tuple(splits)
    if not splits:
        return []
    placeholders = ", ".join("?" for _ in splits)
    sql = f"""
        SELECT li.submission_id, li.doc_type, li.doc_id, li.line_no, li.hs_code,
               li.description, li.qty, li.unit, li.unit_price, li.line_total,
               li.shipment_id
        FROM line_items li
        JOIN shipments sh ON sh.shipment_id = li.shipment_id
        JOIN split sp ON sp.family_id = sh.family_id
        WHERE sp.split IN ({placeholders})
        ORDER BY li.shipment_id, li.doc_type, li.submission_id, li.line_no
    """
    return [dict(row) for row in connection.execute(sql, splits)]


def export_csvs(connection, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    order = {
        "parties": "party_id", "banks": "bank_id", "submissions": "submission_id",
        "orders": "order_no", "invoices": "submission_id", "packing_lists": "pl_no",
        "transport_docs": "bl_no", "declarations": "gd_no", "line_items": "submission_id, doc_type, line_no",
    }
    for table, columns in VISIBLE_EXPORTS.items():
        if table == "financial_instruments":
            sql = """
                SELECT b.name AS bank_name, f.number, f.issue_date, f.value, f.quantity,
                       f.price, f.validity, f.payment_mode
                FROM financial_instruments f LEFT JOIN banks b ON b.bank_id = f.bank_id
                ORDER BY f.number
            """
            rows = [dict(row) for row in connection.execute(sql)]
            for row in rows:
                if row["number"] is None:
                    row["bank_name"] = ""
        else:
            rows = _table_rows(connection, table, columns, order[table])
        if table == "parties":
            for row in rows:
                modes = json.loads(row["allowed_payment_modes"]) if row["allowed_payment_modes"] else []
                row["allowed_payment_modes"] = "|".join(modes)
        write_csv(directory / f"{table}.csv", columns, rows)
    write_csv(directory / "invoice_flat.csv", INVOICE_FLAT_COLUMNS, invoice_flat_rows(connection))


def export_hidden(connection, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    order = {"labels": "invoice_id", "mutation_log": "mutation_id", "split": "family_id"}
    for table, columns in HIDDEN_EXPORTS.items():
        rows = _table_rows(connection, table, columns, order[table])
        write_csv(directory / f"{table}.csv", columns, rows)


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def table_counts(connection):
    return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in VISIBLE_EXPORTS}
