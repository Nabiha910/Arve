"""Independent integrity checks for the SQLite master and exported CSVs."""

from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
import math
from pathlib import Path
import re
import sqlite3

from .allocation import largest_remainder, round_half_up, submission_counts
from .augmentation import SYNTHETIC_TYPES, synthetic_copy_count
from .config import ALTERATIONS, CATEGORIES, COUNTRIES, ValidatedConfig
from .normalization import Normalizer
from .schema import FORBIDDEN_FEATURE_TOKENS, HIDDEN_EXPORTS, INVOICE_FLAT_COLUMNS, VISIBLE_EXPORTS


class IntegrityValidator:
    def __init__(self, config, connection, exports=None):
        if not isinstance(config, ValidatedConfig):
            raise TypeError("validation requires a ValidatedConfig")
        self.config = config
        self.data = config.data
        self.connection = connection
        self.exports = Path(exports) if exports else None
        self.norm = Normalizer(self.data)
        self.findings = []
        self.checks = Counter()

    def expect(self, condition, path, message):
        self.checks["assertions"] += 1
        if not condition:
            self.findings.append({"path": path, "message": message})

    def _rows(self, table):
        return [dict(row) for row in self.connection.execute(f"SELECT * FROM {table}")]

    def _load(self):
        self.parties = {row["party_id"]: row for row in self._rows("parties")}
        self.banks = {row["bank_id"]: row for row in self._rows("banks")}
        self.shipments = {row["shipment_id"]: row for row in self._rows("shipments")}
        self.submissions = {row["submission_id"]: row for row in self._rows("submissions")}
        self.invoices = {row["invoice_id"]: row for row in self._rows("invoices")}
        self.invoice_by_submission = {row["submission_id"]: row for row in self.invoices.values()}
        self.orders = {row["shipment_id"]: row for row in self._rows("orders")}
        self.packing = {row["shipment_id"]: row for row in self._rows("packing_lists")}
        self.transport = {row["shipment_id"]: row for row in self._rows("transport_docs")}
        self.declarations = {row["shipment_id"]: row for row in self._rows("declarations")}
        self.instruments = {row["shipment_id"]: row for row in self._rows("financial_instruments")}
        self.labels = {row["invoice_id"]: row for row in self._rows("labels")}
        self.split = {row["family_id"]: row["split"] for row in self._rows("split")}
        self.base_by_shipment = {}
        self.base_submission_by_shipment = {}
        for submission in self.submissions.values():
            if submission["is_base"]:
                self.base_by_shipment[submission["shipment_id"]] = self.invoices[submission["invoice_id"]]
                self.base_submission_by_shipment[submission["shipment_id"]] = submission
        self.lines = self._rows("line_items")
        self.support_lines = defaultdict(list)
        self.invoice_lines = defaultdict(list)
        for line in self.lines:
            if line["doc_type"] == "invoice":
                self.invoice_lines[line["submission_id"]].append(line)
            else:
                self.support_lines[(line["shipment_id"], line["doc_type"])].append(line)
        for group in self.support_lines.values():
            group.sort(key=lambda row: row["line_no"])
        for group in self.invoice_lines.values():
            group.sort(key=lambda row: row["line_no"])
        self.mutations = defaultdict(list)
        for row in self._rows("mutation_log"):
            self.mutations[row["invoice_id"]].append(row)
        self.catalogue = {}
        self.category_codes = {}
        for category, rows in self.data["catalogues"]["hs_by_category"].items():
            self.category_codes[category] = {row["code"] for row in rows}
            for row in rows:
                self.catalogue[row["code"]] = row

    def validate(self):
        self._load()
        self._check_database()
        self._check_counts()
        self._check_parties()
        self._check_shipments()
        self._check_support_documents()
        self._check_lines()
        self._check_invoices()
        self._check_labels_and_mutations()
        self._check_splits()
        self._check_synthetic_augmentation()
        self._check_exporter_skew()
        if self.exports is not None:
            self._check_exports()
        return {
            "ok": not self.findings,
            "findings": self.findings,
            "assertions": self.checks["assertions"],
            "counts": {
                "shipments": len(self.shipments), "submissions": len(self.submissions),
                "invoices": len(self.invoices), "line_items": len(self.lines),
                "labels": len(self.labels), "mutation_log": sum(map(len, self.mutations.values())),
            },
        }

    def _check_database(self):
        integrity = self.connection.execute("PRAGMA integrity_check").fetchone()[0]
        self.expect(integrity == "ok", "database.integrity", f"SQLite integrity_check returned {integrity}")
        foreign = list(self.connection.execute("PRAGMA foreign_key_check"))
        self.expect(not foreign, "database.foreign_keys", f"foreign key violations: {foreign[:5]}")
        expected_tables = {
            "parties", "banks", "shipments", "submissions", "orders", "invoices",
            "packing_lists", "transport_docs", "declarations", "financial_instruments",
            "line_items", "labels", "mutation_log", "split", "run_metadata",
        }
        actual = {row[0] for row in self.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.expect(expected_tables.issubset(actual), "database.schema", "required tables are missing")
        self.expect(len(self.submissions) == len(self.invoices) == len(self.labels), "database.cardinality", "submissions, invoices and labels must be one-to-one")
        for line in self.lines:
            path = f"line_items.{line['line_id']}"
            if line["doc_type"] == "invoice":
                self.expect(line["submission_id"] in self.submissions, path, "invoice line has no submission")
            else:
                self.expect(line["submission_id"] is None, path, "shared support line must not belong to one submission")

    def _check_counts(self):
        expected = submission_counts(self.config.shipments)
        self.expect(len(self.shipments) == self.config.shipments, "counts.shipments", f"expected {self.config.shipments}")
        self.expect(sum(row["is_base"] for row in self.submissions.values()) == self.config.shipments, "counts.base", "base submission count mismatch")
        labels = list(self.labels.values())
        original_labels = [row for row in labels if not row["is_synthetic"]]
        clean = sum(row["is_altered"] == "N" and row["is_duplicate"] == "N" for row in original_labels)
        altered = sum(row["is_altered"] == "Y" for row in original_labels)
        duplicates = sum(row["is_duplicate"] == "Y" for row in original_labels)
        clean_by_split = Counter(
            row["split"]
            for row in original_labels
            if row["is_altered"] == "N" and row["is_duplicate"] == "N"
        )
        expected_synthetic = sum(
            len(SYNTHETIC_TYPES) * synthetic_copy_count(clean_by_split[split_name])
            for split_name in ("train", "val")
        )
        self.expect(
            len(self.submissions) == expected["submissions"] + expected_synthetic,
            "counts.submissions",
            f"expected {expected['submissions'] + expected_synthetic}",
        )
        self.expect(clean == expected["clean"], "counts.clean", f"expected {expected['clean']}, got {clean}")
        self.expect(altered == expected["altered"], "counts.altered", f"expected {expected['altered']}, got {altered}")
        self.expect(duplicates == expected["duplicates"], "counts.duplicates", f"expected {expected['duplicates']}, got {duplicates}")
        self.expect(
            sum(row["is_altered"] == "Y" for row in labels)
            == expected["altered"] + expected_synthetic,
            "counts.altered_with_synthetic",
            "altered total must include the expected synthetic positives",
        )
        category_counts = Counter(row["commodity_category"] for row in self.shipments.values())
        expected_categories = largest_remainder(self.config.shipments, self.data["sampling"]["category_weights"], CATEGORIES)
        self.expect(dict(category_counts) == expected_categories, "counts.categories", f"expected exact quotas {expected_categories}")
        alteration_counts = Counter(row["alteration_type"] for row in original_labels if row["alteration_type"])
        expected_alterations = largest_remainder(expected["altered"], {key: 1 for key in ALTERATIONS}, ALTERATIONS)
        self.expect(dict(alteration_counts) == expected_alterations, "counts.alterations", f"expected exact quotas {expected_alterations}")
        duplicate_counts = Counter(row["duplicate_type"] for row in original_labels if row["duplicate_type"])
        expected_duplicates = largest_remainder(expected["duplicates"], self.data["duplicates"]["weights"], ("exact_copy", "near_copy", "other_bank_resubmission"))
        self.expect(dict(duplicate_counts) == expected_duplicates, "counts.duplicate_types", f"expected exact quotas {expected_duplicates}")
        near_invoices = {
            invoice_id for invoice_id, rows in self.mutations.items()
            if any(row["mutation_type"].startswith("near_copy_") for row in rows)
        }
        near_counts = Counter(
            next(row["mutation_type"].removeprefix("near_copy_") for row in self.mutations[invoice_id] if row["mutation_type"].startswith("near_copy_"))
            for invoice_id in near_invoices
        )
        expected_near = largest_remainder(expected_duplicates["near_copy"], self.data["duplicates"]["near_weights"], ("invoice_no", "total", "invoice_date"))
        self.expect(dict(near_counts) == expected_near, "counts.near_copy_types", f"expected exact quotas {expected_near}")
        for table in ("orders", "packing_lists", "transport_docs", "declarations"):
            count = self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.expect(count == self.config.shipments, f"counts.{table}", "support document count mismatch")

    def _check_parties(self):
        self.expect(len(self.parties) == self.data["parties"]["exporters"] + self.data["parties"]["importers"], "parties.count", "party count mismatch")
        exporters = [row for row in self.parties.values() if row["role"] == "exporter"]
        importers = [row for row in self.parties.values() if row["role"] == "importer"]
        self.expect(len(exporters) == self.data["parties"]["exporters"], "parties.exporters", "exporter count mismatch")
        self.expect(len(importers) == self.data["parties"]["importers"], "parties.importers", "importer count mismatch")
        ntns = [row["ntn"] for row in exporters]
        self.expect(len(set(ntns)) == len(ntns) and all(re.fullmatch(r"\d{8}", value or "") for value in ntns), "parties.ntn", "exporter NTNs must be unique eight-digit strings")
        for role, rows in (("exporter", exporters), ("importer", importers)):
            self.expect(all(self.norm.name(row["name"]) for row in rows), f"parties.{role}.names", "canonical party names must be nonempty")
        importer_names = [self.norm.name(row["name"]) for row in importers]
        self.expect(
            len(importer_names) == len(set(importer_names)),
            "parties.importers.names",
            "importer names must be unique after normalization",
        )
        for row in exporters:
            path = f"parties.{row['party_id']}"
            self.expect(row["country"] == "PAK", path, "exporter country must be PAK")
            self.expect(all(row[key] for key in ("ntn", "contact", "iban", "mobile", "email")), path, "exporter bank profile is incomplete")
            self.expect(bool(re.fullmatch(r"PK\d{2}[A-Z]{4}\d{16}", row["iban"] or "")), path, "synthetic IBAN format mismatch")
            self.expect(bool(re.fullmatch(r"\+92 3\d{2} \d{7}", row["mobile"] or "")), path, "synthetic mobile format mismatch")
            self.expect((row["email"] or "").endswith("@example.com"), path, "synthetic email must use example.com")
            self.expect(row["name"].endswith(self.data["names"]["exporter_suffix"]), path, "exporter canonical suffix mismatch")
            modes = json.loads(row["allowed_payment_modes"])
            self.expect(bool(modes) and set(modes).issubset({"LC", "CONTRACT_COLLECTION", "ADVANCE"}), path, "invalid allowed payment modes")
        for row in importers:
            path = f"parties.{row['party_id']}"
            self.expect(row["country"] in COUNTRIES, path, "unknown importer country")
            self.expect(row["name"].endswith(self.data["names"]["importer_suffixes"][row["country"]]), path, "importer canonical suffix mismatch")
            self.expect(all(row[key] is None for key in ("ntn", "iban", "mobile", "allowed_payment_modes")), path, "importer has exporter-only bank fields")

    def _check_shipments(self):
        start = date.fromisoformat(self.data["dates"]["start"])
        end = date.fromisoformat(self.data["dates"]["end"])
        for shipment_id, row in self.shipments.items():
            path = f"shipments.{shipment_id}"
            category = row["commodity_category"]
            self.expect(category in CATEGORIES, path, "unknown commodity category")
            self.expect(row["exporter_id"] in self.parties and row["importer_id"] in self.parties, path, "unknown party linkage")
            importer = self.parties[row["importer_id"]]
            exporter = self.parties[row["exporter_id"]]
            self.expect(importer["country"] == row["destination_country"], path, "destination and importer country differ")
            self.expect(row["currency"] in self.data["sampling"]["currencies"][row["destination_country"]], path, "currency is not permitted for destination")
            self.expect(row["payment_term"] in self.data["sampling"]["payment_weights"], path, "unsupported payment term")
            if row["payment_term"] not in ("OA", "WP"):
                instrument_mode = (
                    "LC" if row["payment_term"] in ("SFC", "UFC")
                    else "ADVANCE" if row["payment_term"] == "ADV"
                    else "CONTRACT_COLLECTION"
                )
                self.expect(instrument_mode in json.loads(exporter["allowed_payment_modes"]), path, "payment term is outside exporter allowed modes")
            self.expect(row["incoterm"] in self.data["sampling"]["incoterm_weights"], path, "unsupported Incoterm")
            self.expect(row["relationship"] in self.data["parties"]["relationship"], path, "unsupported relationship")
            self.expect(row["transport_mode"] in ("1", "4"), path, "unsupported transport mode")
            coupling = self.data["sampling"]["coupling"]
            if category in coupling["textile_categories"]:
                self.expect(row["destination_country"] in coupling["textile_destinations"], path, "textile destination violates coupling")
            elif category in coupling["bulk_categories"]:
                self.expect(row["destination_country"] in coupling["bulk_destinations"], path, "bulk destination violates coupling")
            if category in ("non-basmati rice", "basmati rice", "petroleum products"):
                self.expect(row["transport_mode"] == "1", path, "rice and petroleum must be maritime")
            mode = "sea" if row["transport_mode"] == "1" else "air"
            self.expect(row["port_of_loading"] in self.data["sampling"]["loading_ports"][row["transport_mode"]], path, "loading port does not match transport mode")
            self.expect(row["port_of_discharge"] in self.data["catalogues"]["foreign_ports"][row["destination_country"]][mode], path, "foreign port does not match mode/country")
            shipment_date = date.fromisoformat(row["shipment_date"])
            order_date = date.fromisoformat(row["order_date"])
            invoice_date = date.fromisoformat(row["invoice_date"])
            self.expect(start <= shipment_date <= end, path, "shipment date outside FY 2025-26")
            self.expect(order_date == shipment_date - timedelta(days=row["lead_time_days"]), path, "order date/lead time mismatch")
            self.expect(order_date < invoice_date <= shipment_date, path, "truth date order is invalid")
            docs_lodged = date.fromisoformat(row["docs_lodged_date"])
            lower, upper = self.data["dates"]["lodgment_offset"]
            self.expect(lower <= (docs_lodged - shipment_date).days <= upper, path, "document lodgment outside configured bounds")
            if row["payment_term"] in ("ADV", "WP"):
                self.expect(row["realization_due_date"] is None, path, "ADV/WP due date must be null")
            else:
                due = date.fromisoformat(row["realization_due_date"])
                limit = self.data["dates"]["due_limits"][row["payment_term"]]
                lower = round_half_up(Decimal(limit) * Decimal(str(self.data["dates"]["due_fraction"])))
                self.expect(lower <= (due - shipment_date).days <= limit, path, "realization due date is outside configured term bounds")

    def _line_signature(self, line):
        return (
            self.norm.code(line["hs_code"]), self.norm.description(line["description"]),
            self.norm.quantity(line["qty"]), line["unit"], self.norm.amount(line["unit_price"]),
            self.norm.amount(line["line_total"]),
        )

    def _check_support_documents(self):
        for shipment_id, shipment in self.shipments.items():
            path = f"shipments.{shipment_id}"
            order = self.orders[shipment_id]
            packing = self.packing[shipment_id]
            transport = self.transport[shipment_id]
            declaration = self.declarations[shipment_id]
            exporter = self.parties[shipment["exporter_id"]]
            importer = self.parties[shipment["importer_id"]]
            self.expect(order["order_no"] == f"PO-{int(shipment_id[3:]):06d}", path + ".order_no", "order number format mismatch")
            self.expect(self.norm.date(order["order_date"]) == date.fromisoformat(shipment["order_date"]), path + ".order_date", "order date mismatch")
            self.expect(self.norm.name(order["seller"]) == self.norm.name(exporter["name"]), path + ".order.seller", "order seller mismatch")
            self.expect(self.norm.name(order["buyer"]) == self.norm.name(importer["name"]), path + ".order.buyer", "order buyer mismatch")
            self.expect(order["incoterm"] == shipment["incoterm"] and order["payment_term"] == shipment["payment_term"] and order["currency"] == shipment["currency"], path + ".order.terms", "order terms mismatch")
            self.expect(order["lead_time_days"] == shipment["lead_time_days"], path + ".order.lead", "lead time mismatch")
            self.expect(order["minimum_order_quantity"] is None, path + ".order.minimum_order_quantity", "minimum order quantity must be null")
            if shipment["payment_term"] in ("SFC", "UFC"):
                self.expect(bool(re.fullmatch(r"LC-\d{8}", order["lc_no"] or "")), path + ".order.lc_no", "LC number required for SFC/UFC")
            else:
                self.expect(order["lc_no"] is None, path + ".order.lc_no", "LC number must be null")
            if shipment["payment_term"] in ("ADV", "WP"):
                self.expect(order["payment_due_date"] is None, path + ".order.payment_due_date", "payment due date must be null")
            else:
                self.expect(self.norm.date(order["payment_due_date"]) == date.fromisoformat(shipment["realization_due_date"]), path + ".order.payment_due_date", "payment due date mismatch")
            deadline = self.norm.date(order["shipment_deadline"])
            shipment_date = date.fromisoformat(shipment["shipment_date"])
            lower, upper = self.data["dates"]["deadline_offset"]
            self.expect(lower <= (deadline - shipment_date).days <= upper, path + ".order.deadline", "shipment deadline outside configured bounds")
            self.expect(self.norm.date(packing["pl_date"]) == date.fromisoformat(shipment["invoice_date"]), path + ".packing.date", "packing date mismatch")
            expected_invoice_no = f"INV-{int(shipment['exporter_id'][3:]):04d}-{shipment_date.year}-{int(shipment_id[3:]):06d}"
            self.expect(packing["invoice_no"] == expected_invoice_no, path + ".packing.invoice_no", "packing invoice number mismatch")
            self.expect(packing["dimensions"] == self.data["packaging"]["dimensions"][packing["package_type"]], path + ".packing.dimensions", "packing dimensions mismatch")
            self.expect(packing["packaging_instructions"] == f"{packing['packages_count']} {packing['package_type']} packages", path + ".packing.instructions", "packing instructions mismatch")
            self.expect(packing["markings"] == f"{expected_invoice_no} 1-{packing['packages_count']}", path + ".packing.markings", "packing markings mismatch")
            self.expect(packing["seller_reference"] is not None and self.norm.name(packing["seller_reference"]) == self.norm.name(exporter["name"]), path + ".packing.seller", "packing seller mismatch")
            self.expect(self.norm.name(packing["buyer_reference"]) == self.norm.name(importer["name"]), path + ".packing.buyer", "packing buyer mismatch")
            self.expect(transport["doc_kind"] == ("BL" if shipment["transport_mode"] == "1" else "AWB"), path + ".transport.kind", "transport document kind mismatch")
            self.expect(self.norm.date(transport["bl_date"]) == shipment_date, path + ".transport.date", "transport date mismatch")
            self.expect(self.norm.name(transport["shipper"]) == self.norm.name(exporter["name"]), path + ".transport.shipper", "transport shipper mismatch")
            self.expect(self.norm.name(transport["consignee"]) == self.norm.name(importer["name"]), path + ".transport.consignee", "transport consignee mismatch")
            self.expect(transport["destination_country"] == shipment["destination_country"], path + ".transport.destination", "transport destination mismatch")
            self.expect(transport["port_of_loading"] == shipment["port_of_loading"] and transport["port_of_discharge"] == shipment["port_of_discharge"], path + ".transport.ports", "transport ports mismatch")
            if shipment["transport_mode"] == "1":
                self.expect(bool(re.fullmatch(r"BL\d{10}", transport["bl_no"])) and bool(re.fullmatch(r"[A-Z]{4}\d{7}", transport["container_no"] or "")), path + ".transport.numbers", "maritime document/container format mismatch")
                self.expect(transport["vessel_or_flight"].startswith("MV "), path + ".transport.vessel", "vessel name must start with MV")
            else:
                self.expect(bool(re.fullmatch(r"AWB-\d{3}-\d{8}", transport["bl_no"])) and bool(re.fullmatch(re.escape(self.data["names"]["flight_prefix"]) + r"\d{3}", transport["vessel_or_flight"])), path + ".transport.numbers", "air document/flight format mismatch")
                self.expect(transport["container_no"] is None, path + ".transport.container", "air container must be null")
            self.expect(declaration["bl_no"] == transport["bl_no"] and self.norm.date(declaration["bl_date"]) == shipment_date, path + ".declaration.transport_link", "declaration transport link mismatch")
            self.expect(declaration["transport_mode"] == shipment["transport_mode"] and declaration["port_of_shipment"] == shipment["port_of_loading"], path + ".declaration.route", "declaration route mismatch")
            self.expect(declaration["destination_country"] == shipment["destination_country"], path + ".declaration.destination", "declaration destination mismatch")
            self.expect(self.norm.name(declaration["consignor"]) == self.norm.name(exporter["name"]), path + ".declaration.consignor", "declaration consignor mismatch")
            self.expect(self.norm.name(declaration["consignee"]) == self.norm.name(importer["name"]), path + ".declaration.consignee", "declaration consignee mismatch")
            self.expect(declaration["declaration_type"] == "export", path + ".declaration.type", "declaration type must be export")
            self.expect(declaration["invoice_no"] == expected_invoice_no, path + ".declaration.invoice_no", "declaration invoice number mismatch")
            gd_date = self.norm.date(declaration["gd_date"])
            self.expect(date.fromisoformat(shipment["invoice_date"]) <= gd_date <= shipment_date, path + ".declaration.gd_date", "GD date outside invoice-to-shipment interval")
            self.expect(declaration["package_type"] == packing["package_type"], path + ".packages.type", "package type mismatch")
            self.expect(declaration["packages_count"] == packing["packages_count"] == transport["packages_count"], path + ".packages.count", "package count mismatch")
            self.expect(self.norm.weight(declaration["gross_weight"]) == self.norm.weight(packing["total_weight"]) == self.norm.weight(transport["gross_weight"]), path + ".weights", "gross weights differ across documents")
            self.expect(self.norm.amount(declaration["total_value"]) == self.norm.amount(shipment["true_value"]), path + ".declaration.value", "declaration value differs from truth")
            self.expect(self.norm.quantity(declaration["total_qty"]) == self.norm.quantity(shipment["true_qty"]), path + ".declaration.qty", "declaration quantity differs from truth")
            self.expect(self.norm.amount(declaration["other_charges"]) == 0, path + ".declaration.other_charges", "other charges must be zero")
            charges = self.data["charges"]
            freight = self.norm.amount(declaration["freight_value"])
            insurance = self.norm.amount(declaration["insurance_value"])
            self.expect((freight > 0) == (shipment["incoterm"] in charges["freight_incoterms"]), path + ".declaration.freight", "freight/incoterm policy mismatch")
            self.expect((insurance > 0) == (shipment["incoterm"] in charges["insurance_incoterms"]), path + ".declaration.insurance", "insurance/incoterm policy mismatch")
            truth_value = self.norm.amount(shipment["true_value"])
            if shipment["incoterm"] in charges["freight_incoterms"]:
                low, high = charges["freight_fraction"]
                low_value = (truth_value * Decimal(str(low))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                high_value = (truth_value * Decimal(str(high))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                self.expect(low_value <= freight <= high_value, path + ".declaration.freight", "freight fraction outside configured bounds")
            if shipment["incoterm"] in charges["insurance_incoterms"]:
                low, high = charges["insurance_fraction"]
                low_value = (truth_value * Decimal(str(low))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                high_value = (truth_value * Decimal(str(high))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                self.expect(low_value <= insurance <= high_value, path + ".declaration.insurance", "insurance fraction outside configured bounds")
            fi = self.instruments.get(shipment_id)
            if shipment["payment_term"] in ("OA", "WP"):
                self.expect(fi is None and declaration["fi_number"] is None, path + ".instrument", "OA/WP instrument and FI number must be null")
            else:
                self.expect(fi is not None and declaration["fi_number"] == fi["number"], path + ".instrument", "financial instrument link mismatch")
                if fi is None:
                    continue
                self.expect(fi["bank_id"] in self.banks, path + ".instrument.bank", "unknown instrument bank")
                issue = self.norm.date(fi["issue_date"])
                validity = self.norm.date(fi["validity"])
                order_date = date.fromisoformat(shipment["order_date"])
                if fi["bank_id"] in self.banks:
                    acronym = self.banks[fi["bank_id"]]["acronym"]
                    pattern = re.escape(acronym) + r"-EXP\d{6}-\d{8}"
                    self.expect(bool(re.fullmatch(pattern, fi["number"] or "")), path + ".instrument.number", "financial instrument number format mismatch")
                    self.expect((fi["number"] or "").endswith(issue.strftime("%d%m%Y")), path + ".instrument.number", "financial instrument date does not match issue date")
                issue_lower, issue_upper = self.data["dates"]["issue_offset"]
                validity_lower, validity_upper = self.data["dates"]["validity_offset"]
                self.expect(issue_lower <= (issue - order_date).days <= issue_upper, path + ".instrument.issue", "FI issue offset mismatch")
                self.expect(validity_lower <= (validity - shipment_date).days <= validity_upper, path + ".instrument.validity", "FI validity offset mismatch")
                self.expect(self.norm.amount(fi["value"]) == self.norm.amount(shipment["true_value"]), path + ".instrument.value", "FI value mismatch")
                self.expect(self.norm.quantity(fi["quantity"]) == self.norm.quantity(shipment["true_qty"]), path + ".instrument.quantity", "FI quantity mismatch")
                expected_mode = "LC" if shipment["payment_term"] in ("SFC", "UFC") else ("ADVANCE" if shipment["payment_term"] == "ADV" else "CONTRACT_COLLECTION")
                self.expect(fi["payment_mode"] == expected_mode, path + ".instrument.mode", "FI payment mode mismatch")
                self.expect(fi["payment_mode"] in json.loads(exporter["allowed_payment_modes"]), path + ".instrument.mode", "FI mode is outside exporter allowed modes")
                base_submission = self.base_submission_by_shipment[shipment_id]
                self.expect(base_submission["submitted_bank_id"] == fi["bank_id"], path + ".instrument.bank", "base submission and instrument banks differ")

    def _check_lines(self):
        for shipment_id, shipment in self.shipments.items():
            path = f"shipments.{shipment_id}.lines"
            order_lines = self.support_lines[(shipment_id, "order")]
            packing_lines = self.support_lines[(shipment_id, "packing_list")]
            declaration_lines = self.support_lines[(shipment_id, "declaration")]
            self.expect(len(order_lines) == len(packing_lines) == len(declaration_lines) and len(order_lines) >= 1, path, "support line counts differ")
            self.expect(len(order_lines) <= len(self.category_codes[shipment["commodity_category"]]), path, "line count exceeds approved catalogue")
            order_sig = [self._line_signature(line) for line in order_lines]
            self.expect(order_sig == [self._line_signature(line) for line in packing_lines], path + ".packing", "packing lines differ from order")
            self.expect(order_sig == [self._line_signature(line) for line in declaration_lines], path + ".declaration", "declaration lines differ from order")
            self.expect(len({line["hs_code"] for line in order_lines}) == len(order_lines), path, "duplicate HS code within truth lines")
            for doc_type, doc_lines, doc_id in (
                ("order", order_lines, self.orders[shipment_id]["order_no"]),
                ("packing_list", packing_lines, self.packing[shipment_id]["pl_no"]),
                ("declaration", declaration_lines, self.declarations[shipment_id]["gd_no"]),
            ):
                self.expect([line["line_no"] for line in doc_lines] == list(range(1, len(doc_lines) + 1)), path + f".{doc_type}.line_no", "support line numbers must be contiguous")
                self.expect(all(line["doc_id"] == doc_id for line in doc_lines), path + f".{doc_type}.doc_id", "support line document link mismatch")
            for line in order_lines:
                lp = f"{path}.{line['line_id']}"
                self.expect(line["hs_code"] in self.category_codes[shipment["commodity_category"]], lp, "truth HS code is not approved for category")
                self.expect(line["unit"] == self.data["sampling"]["quantity_price"][shipment["commodity_category"]]["unit"], lp, "truth unit mismatch")
                self.expect(self._valid_line_arithmetic(line, shipment), lp, "line arithmetic/quantity invariant failed")
                self.expect(self.norm.description(line["description"]) == self.norm.description(self.catalogue[line["hs_code"]]["description"]), lp, "description does not match approved source entry")
            true_qty = sum((self.norm.quantity(line["qty"]) for line in order_lines), Decimal(0))
            true_value = sum((self.norm.amount(line["line_total"]) for line in order_lines), Decimal(0))
            self.expect(true_qty == self.norm.quantity(shipment["true_qty"]), path + ".true_qty", "truth quantity mismatch")
            self.expect(true_value == self.norm.amount(shipment["true_value"]), path + ".true_value", "truth value mismatch")
            package = self.data["packaging"]["parameters"][shipment["commodity_category"]]
            net = (true_qty * Decimal(str(package["kg_per_unit"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            gross = self.norm.weight(self.packing[shipment_id]["total_weight"])
            low, high = map(Decimal, map(str, self.data["packaging"]["gross_multiplier"]))
            self.expect(self.norm.weight(self.packing[shipment_id]["net_weight"]) == net, path + ".net_weight", "net weight mismatch")
            self.expect(net * low <= gross <= net * high, path + ".gross_weight", "gross multiplier outside configured bounds")
            expected_packages = math.ceil(true_qty / Decimal(str(package["units_per_package"])))
            self.expect(self.packing[shipment_id]["packages_count"] == expected_packages, path + ".packages", "package count mismatch")

    def _valid_line_arithmetic(self, line, shipment):
        quantity = self.norm.quantity(line["qty"])
        price = self.norm.amount(line["unit_price"])
        total = self.norm.amount(line["line_total"])
        step = Decimal(self.data["sampling"]["quantity_price"][shipment["commodity_category"]]["step"])
        return quantity >= step and quantity == quantity.to_integral_value() and quantity % step == 0 and price >= Decimal("0.01") and total == (quantity * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def _expected_invoice(self, shipment):
        exporter = self.parties[shipment["exporter_id"]]
        importer = self.parties[shipment["importer_id"]]
        order = self.orders[shipment["shipment_id"]]
        packing = self.packing[shipment["shipment_id"]]
        return {
            "invoice_no": packing["invoice_no"], "invoice_date": date.fromisoformat(shipment["invoice_date"]),
            "seller": self.norm.name(exporter["name"]), "buyer": self.norm.name(importer["name"]),
            "final_recipient_name": self.norm.name(importer["name"]),
            "final_recipient_address": importer["address"], "final_recipient_contact": importer["contact"],
            "order_no": order["order_no"], "po_date": date.fromisoformat(shipment["order_date"]),
            "incoterm": shipment["incoterm"], "country_of_origin": "PAK",
            "port_of_loading": shipment["port_of_loading"], "port_of_destination": shipment["port_of_discharge"],
            "total_value": self.norm.amount(shipment["true_value"]), "payment_term": shipment["payment_term"],
            "weight": self.norm.weight(packing["total_weight"]), "reason_for_export": None,
            "currency": shipment["currency"], "number_of_goods": self.norm.quantity(shipment["true_qty"]),
        }

    def _invoice_signature(self, invoice):
        return {
            "invoice_no": invoice["invoice_no"], "invoice_date": self.norm.date(invoice["invoice_date"]),
            "seller": self.norm.name(invoice["seller"]), "buyer": self.norm.name(invoice["buyer"]),
            "final_recipient_name": self.norm.name(invoice["final_recipient_name"]),
            "final_recipient_address": invoice["final_recipient_address"],
            "final_recipient_contact": invoice["final_recipient_contact"],
            "order_no": invoice["order_no"], "po_date": self.norm.date(invoice["po_date"]),
            "incoterm": invoice["incoterm"], "country_of_origin": invoice["country_of_origin"],
            "port_of_loading": invoice["port_of_loading"], "port_of_destination": invoice["port_of_destination"],
            "total_value": self.norm.amount(invoice["total_value"]), "payment_term": invoice["payment_term"],
            "weight": self.norm.weight(invoice["weight"]), "reason_for_export": invoice["reason_for_export"],
            "currency": invoice["currency"], "number_of_goods": self.norm.quantity(invoice["number_of_goods"]),
        }

    def _allowed_header_changes(self, label):
        if label["is_altered"] == "Y":
            return {
                "amount_changed": {"total_value"}, "quantity_changed": {"total_value", "number_of_goods"},
                "item_changed": set(), "date_order_broken": {"invoice_date"},
                "party_name_changed": {"seller", "buyer", "final_recipient_name", "final_recipient_address", "final_recipient_contact"},
                "invoice_no_changed": {"invoice_no"},
            }[label["alteration_type"]]
        if label["duplicate_type"] == "near_copy":
            types = {row["mutation_type"] for row in self.mutations[label["invoice_id"]]}
            if "near_copy_invoice_no" in types:
                return {"invoice_no"}
            if "near_copy_total" in types:
                return {"total_value"}
            if "near_copy_invoice_date" in types:
                return {"invoice_date"}
        return set()

    def _check_invoices(self):
        for submission_id, invoice in self.invoice_by_submission.items():
            path = f"invoices.{invoice['invoice_id']}"
            submission = self.submissions[submission_id]
            shipment = self.shipments[submission["shipment_id"]]
            label = self.labels[invoice["invoice_id"]]
            actual = self._invoice_signature(invoice)
            expected = self._expected_invoice(shipment)
            allowed = self._allowed_header_changes(label)
            changed = {key for key in expected if actual[key] != expected[key]}
            self.expect(changed.issubset(allowed), path + ".header", f"unexpected invoice differences: {sorted(changed - allowed)}")
            self.expect(actual["final_recipient_name"] == actual["buyer"], path + ".recipient", "final recipient must equal buyer")
            self.expect(actual["reason_for_export"] is None, path + ".reason_for_export", "reason for export must be null")
            if label["is_altered"] == "Y" and label["alteration_type"] == "date_order_broken":
                order_date = date.fromisoformat(shipment["order_date"])
                shipment_date = date.fromisoformat(shipment["shipment_date"])
                self.expect(not (order_date < actual["invoice_date"] <= shipment_date), path + ".date", "date mutation did not break date order")
            if label["is_altered"] == "Y" and label["alteration_type"] == "party_name_changed":
                seller_changed = actual["seller"] != expected["seller"]
                buyer_changed = actual["buyer"] != expected["buyer"]
                self.expect(seller_changed != buyer_changed, path + ".party", "exactly one party role must change")
            if submission["is_base"]:
                self.expect(self.norm.date(submission["submission_date"]) == date.fromisoformat(shipment["invoice_date"]), path + ".submission_date", "base submission date must equal invoice truth date")
            truth = [self._line_signature(line) for line in self.support_lines[(shipment["shipment_id"], "order")]]
            lines = self.invoice_lines[submission_id]
            self.expect(len(lines) == len(truth), path + ".lines", "invoice line count mismatch")
            actual_sigs = [self._line_signature(line) for line in lines]
            differences = []
            for index, (left, right) in enumerate(zip(truth, actual_sigs), 1):
                fields = [name for name, a, b in zip(("hs_code", "description", "qty", "unit", "unit_price", "line_total"), left, right) if a != b]
                if fields:
                    differences.append((index, set(fields)))
            mutation = label["alteration_type"] if label["is_altered"] == "Y" else None
            near = None
            if label["duplicate_type"] == "near_copy":
                near = next((row["mutation_type"].removeprefix("near_copy_") for row in self.mutations[invoice["invoice_id"]] if row["mutation_type"].startswith("near_copy_")), None)
            expected_differences = {
                "amount_changed": [{"unit_price", "line_total"}],
                "quantity_changed": [{"qty", "line_total"}],
                "item_changed": [{"hs_code", "description"}],
            }
            if mutation in expected_differences:
                self.expect(len(differences) == 1 and differences[0][1] == expected_differences[mutation][0], path + ".mutation_lines", "mutation did not change exactly the required line fields")
            elif near == "total":
                self.expect(len(differences) == 1 and differences[0][1] == {"unit_price", "line_total"}, path + ".near_lines", "near-copy total changed the wrong fields")
            else:
                self.expect(not differences, path + ".lines", f"unexpected invoice line differences: {differences}")
            total = sum((self.norm.amount(line["line_total"]) for line in lines), Decimal(0))
            quantity = sum((self.norm.quantity(line["qty"]) for line in lines), Decimal(0))
            self.expect(total == actual["total_value"], path + ".total", "invoice total is not the sum of invoice lines")
            self.expect(quantity == actual["number_of_goods"], path + ".number_of_goods", "number of goods is not the sum of invoice quantities")
            self.expect(actual["weight"] == self.norm.weight(self.packing[shipment["shipment_id"]]["total_weight"]), path + ".weight", "invoice weight differs from packing gross weight")
            for line in lines:
                lp = f"{path}.lines.{line['line_id']}"
                self.expect(line["doc_id"] == invoice["invoice_no"], lp, "invoice line doc_id mismatch")
                self.expect(line["hs_code"] in self.catalogue, lp, "invoice HS code is not in the approved catalogue")
                self.expect(self._valid_line_arithmetic(line, shipment), lp, "invoice line arithmetic/quantity invariant failed")
                self.expect(self.norm.description(line["description"]) == self.norm.description(self.catalogue[line["hs_code"]]["description"]), lp, "invoice description does not match its approved source code")
            if label["duplicate_type"] == "near_copy" and near == "invoice_date":
                original = self.invoices[label["original_invoice_id"]]
                self.expect(actual["invoice_date"] < self.norm.date(original["invoice_date"]), path + ".near_date", "near-copy date must move earlier")
                self.expect(actual["invoice_date"] > date.fromisoformat(shipment["order_date"]), path + ".near_date", "near-copy date must remain after order date")

    def _check_labels_and_mutations(self):
        for invoice_id, label in self.labels.items():
            path = f"labels.{invoice_id}"
            invoice = self.invoices[invoice_id]
            submission = self.submissions[invoice["submission_id"]]
            altered = label["is_altered"] == "Y"
            duplicate = label["is_duplicate"] == "Y"
            self.expect(not (altered and duplicate), path, "altered and duplicate labels are mutually exclusive")
            if label["is_synthetic"]:
                self.expect(
                    submission["is_base"] == 0 and not duplicate,
                    path,
                    "synthetic submissions cannot be base or duplicate rows",
                )
            else:
                self.expect((submission["is_base"] == 1) != duplicate, path, "base/duplicate submission label mismatch")
            logs = self.mutations[invoice_id]
            self._check_numeric_only_mutations(invoice_id, logs)
            if altered:
                valid_origin = (
                    label["original_invoice_id"] is not None
                    if label["is_synthetic"]
                    else label["original_invoice_id"] is None
                )
                self.expect(label["alteration_type"] in ALTERATIONS and label["duplicate_type"] is None and valid_origin, path, "invalid altered label")
                self.expect(bool(logs) and all(row["mutation_type"] == label["alteration_type"] for row in logs), path + ".mutation_log", "altered invoice must have matching mutation log entries")
            elif duplicate:
                self.expect(label["alteration_type"] is None and label["duplicate_type"] in ("exact_copy", "near_copy", "other_bank_resubmission"), path, "invalid duplicate label")
                original = self.invoices.get(label["original_invoice_id"])
                self.expect(original is not None, path, "original invoice is missing")
                if original:
                    original_label = self.labels[original["invoice_id"]]
                    original_submission = self.submissions[original["submission_id"]]
                    self.expect(original_label["is_altered"] == "N" and original_label["is_duplicate"] == "N", path, "duplicate original must be clean")
                    self.expect(original_submission["is_base"] == 1, path, "duplicate original must be a base invoice")
                    self.expect(original["shipment_id"] == invoice["shipment_id"], path, "duplicate changed shipment/family")
                    self.expect(self.norm.date(original_submission["submission_date"]) < self.norm.date(submission["submission_date"]), path, "duplicate must arrive after its original")
                    lower, upper = self.data["duplicates"]["arrival_offset"]
                    arrival_days = (self.norm.date(submission["submission_date"]) - self.norm.date(original_submission["submission_date"])).days
                    self.expect(lower <= arrival_days <= upper, path, "duplicate arrival offset is outside configured bounds")
                if label["duplicate_type"] == "near_copy":
                    self.expect(bool(logs) and all(row["mutation_type"].startswith("near_copy_") for row in logs), path + ".mutation_log", "near copy must have matching mutation log entries")
                else:
                    self.expect(not logs, path + ".mutation_log", "exact/other-bank duplicate must not have mutations")
                original_submission = self.submissions[original["submission_id"]] if original else None
                if original_submission:
                    same_bank = submission["submitted_bank_id"] == original_submission["submitted_bank_id"]
                    if label["duplicate_type"] == "other_bank_resubmission":
                        self.expect(not same_bank, path + ".bank", "other-bank resubmission must use a different bank")
            else:
                self.expect(label["alteration_type"] is None and label["duplicate_type"] is None and label["original_invoice_id"] is None, path, "invalid clean label")
                self.expect(not logs, path + ".mutation_log", "clean invoice must not have mutations")
            if not label["is_synthetic"]:
                self.expect(label["source_submission_id"] is None, path + ".source_submission_id", "original submissions cannot have a synthetic source")
            expected_fields = {
                "amount_changed": {"unit_price", "line_total", "total_value"},
                "quantity_changed": {"qty", "line_total", "total_value", "number_of_goods"},
                "item_changed": {"hs_code", "description"}, "date_order_broken": {"invoice_date"},
                "invoice_no_changed": {"invoice_no"},
            }
            if altered and label["alteration_type"] in expected_fields:
                self.expect({row["field"] for row in logs} == expected_fields[label["alteration_type"]], path + ".mutation_fields", "mutation log fields do not match semantics")
            if altered and label["alteration_type"] == "party_name_changed":
                fields = {row["field"] for row in logs}
                self.expect("seller" in fields or "buyer" in fields, path + ".mutation_fields", "party mutation log lacks seller/buyer")

    def _check_numeric_only_mutations(self, invoice_id, logs):
        money_fields = {"unit_price", "line_total", "total_value"}
        numeric_mutations = {"amount_changed", "quantity_changed", "near_copy_total"}
        primary_fields = {"amount_changed": "unit_price", "quantity_changed": "qty"}
        forced_values = set()
        for row in logs:
            path = f"mutation_log.{invoice_id}.{row['field']}"
            mutation_type = row["mutation_type"]
            field = row["field"]
            forced = row["forced_min_step"]
            forced_values.add(forced)
            self.expect(forced in (0, 1), path + ".forced_min_step", "forced_min_step must be logged as a boolean")
            try:
                if field in money_fields:
                    old = self.norm.amount(row["old"])
                    new = self.norm.amount(row["new"])
                    changed = old is not None and new is not None and old != new
                    self.expect(changed, path, "mutation must change the normalized field value")
                    if mutation_type in numeric_mutations:
                        self.expect(changed and abs(new - old) >= Decimal("0.01"), path, "numeric mutation must change money by at least 0.01")
                elif field in {"qty", "number_of_goods"}:
                    old = self.norm.quantity(row["old"])
                    new = self.norm.quantity(row["new"])
                    self.expect(old != new, path, "mutation must change the normalized field value")
                elif field == "invoice_date":
                    old = self.norm.date(row["old"])
                    new = self.norm.date(row["new"])
                    self.expect(old != new, path, "mutation must change the normalized field value")
                elif field in {"seller", "buyer", "final_recipient_name"}:
                    old = self.norm.name(row["old"])
                    new = self.norm.name(row["new"])
                    self.expect(old != new, path, "mutation must change the normalized field value")
                elif field == "description":
                    old = self.norm.description(row["old"])
                    new = self.norm.description(row["new"])
                    self.expect(old != new, path, "mutation must change the normalized field value")
                elif field == "hs_code":
                    old = self.norm.code(row["old"])
                    new = self.norm.code(row["new"])
                    self.expect(old != new, path, "mutation must change the normalized field value")
                else:
                    old, new = row["old"], row["new"]
                    self.expect(old is not None and new is not None and old != new, path, "mutation must change the normalized field value")

                primary_field = primary_fields.get(mutation_type)
                if field == primary_field:
                    old_value = self.norm.amount(row["old"]) if field == "unit_price" else self.norm.quantity(row["old"])
                    new_value = self.norm.amount(row["new"]) if field == "unit_price" else self.norm.quantity(row["new"])
                    expected_percent = (new_value - old_value) * 100 / old_value
                    actual_percent = Decimal(row["change_percent"])
                    self.expect(actual_percent == expected_percent, path + ".change_percent", "logged percentage is not the real normalized value change")
                else:
                    self.expect(row["change_percent"] is None, path + ".change_percent", "change percentage belongs on the primary numeric field")

                if forced == 1 and field == primary_field:
                    if mutation_type == "amount_changed":
                        valid_step = abs(self.norm.amount(row["new"]) - self.norm.amount(row["old"])) == Decimal("0.01")
                    else:
                        shipment = self.shipments[self.invoices[invoice_id]["shipment_id"]]
                        step = Decimal(self.data["sampling"]["quantity_price"][shipment["commodity_category"]]["step"])
                        valid_step = abs(self.norm.quantity(row["new"]) - self.norm.quantity(row["old"])) == step
                    self.expect(valid_step, path + ".forced_min_step", "forced mutation did not use the smallest field step")
                if forced == 1:
                    self.expect(field == primary_field or mutation_type in primary_fields, path + ".forced_min_step", "forced_min_step is only valid for numeric mutations")
            except (TypeError, ValueError):
                self.expect(False, path, "mutation values cannot be normalized")
        if logs:
            self.expect(len(forced_values) == 1, f"mutation_log.{invoice_id}.forced_min_step", "forced_min_step must be consistent across mutation rows")

    def _check_splits(self):
        families = list(self.split)
        self.expect(len(families) == self.config.shipments, "split.families", "split must contain every family")
        targets = largest_remainder(self.config.shipments, self.data["split"]["proportions"], ("train", "val", "test"))
        counts = Counter(self.split.values())
        self.expect(dict(counts) == targets, "split.counts", f"expected exact family quotas {targets}")
        held_out = set(self.data["split"]["held_out_types"])
        for invoice_id, label in self.labels.items():
            path = f"labels.{invoice_id}.split"
            self.expect(label["family_id"] in self.split, path, "label family is absent from split table")
            if label["family_id"] in self.split:
                self.expect(label["split"] == self.split[label["family_id"]], path, "label and family split differ")
            if label["alteration_type"] in held_out and not label["is_synthetic"]:
                self.expect(label["split"] == "test", path, "held-out alteration family is not in test")

    def _check_synthetic_augmentation(self):
        labels_by_submission = {
            self.invoices[invoice_id]["submission_id"]: label
            for invoice_id, label in self.labels.items()
        }
        sources_by_group = defaultdict(list)
        synthetic_counts = Counter()
        clean_counts = Counter()
        for label in self.labels.values():
            if not label["is_synthetic"]:
                if label["is_altered"] == "N" and label["is_duplicate"] == "N":
                    clean_counts[label["split"]] += 1
                continue

            path = f"synthetic.{label['invoice_id']}"
            synthetic_counts[(label["split"], label["alteration_type"])] += 1
            self.expect(label["split"] in ("train", "val"), path, "synthetic rows cannot enter test")
            self.expect(label["is_altered"] == "Y" and label["is_duplicate"] == "N", path, "synthetic rows must be altered non-duplicates")
            self.expect(label["alteration_type"] in SYNTHETIC_TYPES, path, "unsupported synthetic alteration type")
            source_id = label["source_submission_id"]
            source_label = labels_by_submission.get(source_id)
            source_submission = self.submissions.get(source_id)
            self.expect(source_label is not None and source_submission is not None, path, "synthetic source submission is missing")
            if source_label is None or source_submission is None:
                continue
            source_invoice = self.invoices[source_submission["invoice_id"]]
            self.expect(source_label["is_altered"] == "N" and source_label["is_duplicate"] == "N", path, "synthetic source must be clean and non-duplicate")
            self.expect(not source_label["is_synthetic"], path, "synthetic source cannot itself be synthetic")
            self.expect(source_label["family_id"] == label["family_id"], path, "synthetic source family changed")
            self.expect(source_label["split"] == label["split"], path, "synthetic source split changed")
            self.expect(source_invoice["invoice_id"] == label["original_invoice_id"], path, "synthetic source invoice link is inconsistent")
            self.expect(source_submission["is_base"] == 1, path, "synthetic source must be a base clean submission")
            sources_by_group[(label["split"], label["alteration_type"])].append(source_id)

        for split_name in ("train", "val"):
            per_type = synthetic_copy_count(clean_counts[split_name])
            used_sources = set()
            for mutation_type in SYNTHETIC_TYPES:
                count = synthetic_counts[(split_name, mutation_type)]
                self.expect(
                    count == per_type,
                    f"synthetic.counts.{split_name}.{mutation_type}",
                    f"expected {per_type}, got {count}",
                )
                sources = sources_by_group[(split_name, mutation_type)]
                self.expect(
                    len(sources) == len(set(sources)),
                    f"synthetic.sources.{split_name}.{mutation_type}",
                    "a clean source invoice was copied more than once",
                )
                self.expect(
                    not used_sources.intersection(sources),
                    f"synthetic.sources.{split_name}",
                    "synthetic alteration source invoices must be disjoint",
                )
                used_sources.update(sources)
        self.expect(
            sum(synthetic_counts[("test", mutation_type)] for mutation_type in SYNTHETIC_TYPES)
            == 0,
            "synthetic.test",
            "test split cannot contain synthetic augmentation",
        )

    def _check_exporter_skew(self):
        top = self.report_top = round_half_up(Decimal(self.data["parties"]["exporters"]) * Decimal(str(self.data["parties"]["top_fraction"])))
        exporter_ids = {row["party_id"] for row in self.parties.values() if row["role"] == "exporter"}
        top_ids = {f"EXP{index:04d}" for index in range(1, top + 1)}
        self.expect(top_ids.issubset(exporter_ids), "parties.skew", "top exporter group is missing")
        counts = Counter(row["exporter_id"] for row in self.shipments.values())
        share = sum(counts[key] for key in top_ids) / self.config.shipments
        tolerance = float(self.data["parties"]["skew_tolerance"])
        self.expect(abs(share - float(self.data["parties"]["top_share"])) <= tolerance, "parties.skew", f"achieved top share {share:.4f} outside tolerance")

    def _read_csv(self, path):
        with Path(path).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            return reader.fieldnames, list(reader)

    def _check_exports(self):
        expected_files = {f"{table}.csv" for table in VISIBLE_EXPORTS} | {"invoice_flat.csv"}
        actual_files = {path.name for path in self.exports.glob("*.csv")}
        self.expect(actual_files == expected_files, "exports.files", f"unexpected root CSV set: {sorted(actual_files ^ expected_files)}")
        if not expected_files.issubset(actual_files):
            return
        for table, columns in VISIBLE_EXPORTS.items():
            header, rows = self._read_csv(self.exports / f"{table}.csv")
            self.expect(tuple(header or ()) == columns, f"exports.{table}.header", "CSV header is not the explicit allowlist")
            count = self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.expect(len(rows) == count, f"exports.{table}.rows", "CSV row count differs from SQLite")
        header, flat = self._read_csv(self.exports / "invoice_flat.csv")
        self.expect(tuple(header or ()) == INVOICE_FLAT_COLUMNS, "exports.invoice_flat.header", "invoice_flat header is not the explicit allowlist")
        self.expect(len(flat) == len(self.submissions), "exports.invoice_flat.rows", "invoice_flat row count mismatch")
        self.expect({row["submission_id"] for row in flat} == set(self.submissions), "exports.invoice_flat.ids", "invoice_flat submission IDs differ from SQLite")
        for filename, columns in (("invoice_flat.csv", INVOICE_FLAT_COLUMNS), ("line_items.csv", VISIBLE_EXPORTS["line_items"])):
            leaked = [column for column in columns if any(token in column for token in FORBIDDEN_FEATURE_TOKENS)]
            self.expect(not leaked, f"exports.{filename}.leakage", f"forbidden feature columns: {leaked}")
        hidden_dir = self.exports / "hidden"
        self.expect(hidden_dir.is_dir(), "exports.hidden", "hidden export directory is missing")
        expected_hidden = {f"{table}.csv" for table in HIDDEN_EXPORTS}
        actual_hidden = {path.name for path in hidden_dir.glob("*.csv")} if hidden_dir.is_dir() else set()
        self.expect(actual_hidden == expected_hidden, "exports.hidden.files", f"unexpected hidden CSV set: {sorted(actual_hidden ^ expected_hidden)}")
        if not expected_hidden.issubset(actual_hidden):
            return
        for table, columns in HIDDEN_EXPORTS.items():
            header, rows = self._read_csv(hidden_dir / f"{table}.csv")
            self.expect(tuple(header or ()) == columns, f"exports.hidden.{table}.header", "hidden CSV header mismatch")
            count = self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.expect(len(rows) == count, f"exports.hidden.{table}.rows", "hidden CSV row count mismatch")


def validate_database(config, database, exports=None):
    database = Path(database)
    if not database.is_file():
        raise FileNotFoundError(f"SQLite master does not exist: {database}")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        return IntegrityValidator(config, connection, exports).validate()
    finally:
        connection.close()
