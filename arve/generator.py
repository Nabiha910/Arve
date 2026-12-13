"""Spec-driven synthetic trade-document dataset generation."""

from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
import math
import random
import re

from .augmentation import SYNTHETIC_SEED, SYNTHETIC_TYPES, synthetic_copy_count
from .allocation import (
    capped_line_weights,
    exporter_assignment,
    family_splits,
    loguniform,
    quota_labels,
    round_half_up,
    submission_counts,
    weighted_choice,
)
from .config import ALTERATIONS, CATEGORIES, ValidatedConfig
from .normalization import Normalizer


class GenerationError(RuntimeError):
    pass


class DatasetGenerator:
    def __init__(self, config):
        if not isinstance(config, ValidatedConfig):
            raise TypeError("generation requires a ValidatedConfig from require_valid")
        self.config = config
        self.data = config.data
        self.rng = random.Random(config.seed)
        self.normalizer = Normalizer(self.data)
        self.shipments = config.shipments
        self.rows = {table: [] for table in (
            "parties", "banks", "shipments", "submissions", "orders", "invoices",
            "packing_lists", "transport_docs", "declarations", "financial_instruments",
            "line_items", "labels", "mutation_log", "split", "run_metadata",
        )}
        self.parties = {"exporter": [], "importer": []}
        self.banks = []
        self.base_records = []
        self.invoice_serial = 0
        self.submission_serial = 0
        self.line_serial = 0
        self.fi_serials = Counter()
        self.used_numbers = set()
        self.report = {}

    def build(self):
        self._build_banks()
        self._build_parties()
        self._build_shipments()
        self._apply_alterations()
        self._build_duplicates()
        self._build_splits_and_labels()
        self._augment_development()
        self._build_report()
        return self.rows, self.report

    def _invoice_id(self):
        self.invoice_serial += 1
        return f"INVROW{self.invoice_serial:06d}"

    def _submission_id(self):
        self.submission_serial += 1
        return f"SUB{self.submission_serial:06d}"

    def _line_id(self):
        self.line_serial += 1
        return f"LINE{self.line_serial:07d}"

    def _build_banks(self):
        for index, bank in enumerate(self.data["catalogues"]["banks"], 1):
            row = {"bank_id": f"BANK{index:03d}", "name": bank["name"], "acronym": bank["acronym"]}
            self.banks.append(row)
            self.rows["banks"].append(row)

    def _unique_base(self, factory, used):
        for _ in range(10000):
            value = factory()
            if value not in used:
                used.add(value)
                return value
        raise GenerationError("could not generate a unique synthetic name")

    def _synthetic_phone(self):
        return f"+92 3{self.rng.randrange(10)}{self.rng.randrange(10)} {self.rng.randrange(10000000):07d}"

    def _synthetic_email(self, name):
        slug = re.sub(r"[^a-z0-9]+", "", name.casefold())[:24]
        return f"{slug}@example.com"

    def _synthetic_iban(self):
        letters = "".join(self.rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(4))
        return f"PK{self.rng.randrange(100):02d}{letters}{self.rng.randrange(10**16):016d}"

    def _build_parties(self):
        names = self.data["names"]
        party_config = self.data["parties"]
        used_exporters = set()
        sectors = [self.data["sampling"]["quantity_price"][category]["sector"] for category in CATEGORIES]
        for index in range(1, party_config["exporters"] + 1):
            base = self._unique_base(
                lambda: f"{self.rng.choice(names['exporter_words'])} {self.rng.choice(names['exporter_words'])} {self.rng.choice(sectors)}",
                used_exporters,
            )
            canonical = f"{base} {names['exporter_suffix']}"
            city = self.rng.choice(party_config["exporter_cities"])
            modes = self.rng.sample(["LC", "CONTRACT_COLLECTION", "ADVANCE"], self.rng.randint(1, 3))
            row = {
                "party_id": f"EXP{index:04d}", "role": "exporter", "name": canonical,
                "address": f"{self.rng.randint(*self.data['mechanics']['address_numbers'])} {self.rng.choice(names['street_words'])} Road, {city}",
                "country": "PAK", "ntn": f"{index:08d}", "contact": self._synthetic_phone(),
                "iban": self._synthetic_iban(), "mobile": self._synthetic_phone(),
                "email": self._synthetic_email(base), "allowed_payment_modes": modes,
            }
            self.parties["exporter"].append(row)
            self.rows["parties"].append(row)

        destination_weights = self.data["sampling"]["destination_weights"]
        used_importers = set()
        for index in range(1, party_config["importers"] + 1):
            country = weighted_choice(self.rng, destination_weights)
            base = self._unique_base(
                lambda: self._importer_name_base(names),
                used_importers,
            )
            suffix = names["importer_suffixes"][country]
            canonical = f"{base} {suffix}"
            ports = self.data["catalogues"]["foreign_ports"][country]
            city = self.rng.choice(ports["sea"] + ports["air"])
            row = {
                "party_id": f"IMP{index:04d}", "role": "importer", "name": canonical,
                "address": f"{self.rng.randint(*self.data['mechanics']['address_numbers'])} {self.rng.choice(names['street_words'])} Road, {city}",
                "country": country, "ntn": None, "contact": self._synthetic_phone(),
                "iban": None, "mobile": None, "email": self._synthetic_email(base),
                "allowed_payment_modes": None,
            }
            self.parties["importer"].append(row)
            self.rows["parties"].append(row)

    def _importer_name_base(self, names):
        words = names["importer_words"]
        first = self.rng.choice(words)
        second = self.rng.choice([word for word in words if word != first])
        trade = self.rng.choice(names["trade_words"])
        return f"{first} {second} {trade}"

    def _format_date(self, value):
        formats = self.data["dates"]["formats"]
        if self.rng.random() < float(self.data["noise"]["date"]):
            fmt = self.rng.choice(formats[1:])
        else:
            fmt = formats[0]
        return value.strftime(fmt)

    def _money(self, value):
        value = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if self.rng.random() < float(self.data["noise"]["amount"]):
            return format(value, ",.2f")
        return format(value, ".2f")

    def _weight(self, value):
        value = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return format(value, ".2f")

    def _text_noise(self, value):
        text = str(value)
        if self.rng.random() >= float(self.data["noise"]["whitespace_case"]):
            return text
        variant = self.rng.choice(("double_space", "trailing", "upper"))
        if variant == "double_space":
            return text.replace(" ", "  ", 1) + " "
        if variant == "trailing":
            return text + " "
        return text.upper()

    def _printed_name(self, canonical, role):
        names = self.data["names"]
        if role == "exporter":
            suffix = names["exporter_suffix"]
            variants = names["exporter_suffix_variants"]
        else:
            country = canonical["country"]
            suffix = names["importer_suffixes"][country]
            variants = names["ltd_variants"] if suffix == "Ltd" else []
        printed_suffix = suffix
        if self.rng.random() < float(self.data["noise"]["suffix"]):
            if variants:
                printed_suffix = self.rng.choice(variants)
            elif "." in suffix:
                printed_suffix = suffix.replace(".", "")
        base = canonical["name"][:-len(suffix)]
        text = f"{base}{printed_suffix}"
        if self.rng.random() < float(self.data["noise"]["personal"]):
            for variant in names["personal_variants"]:
                if re.search(r"\b" + re.escape(variant) + r"\b", text):
                    text = re.sub(r"\b" + re.escape(variant) + r"\b", self.rng.choice(names["personal_variants"]), text)
                    break
        return self._text_noise(text)

    def _description_noise(self, description):
        text = str(description)
        if self.rng.random() < float(self.data["noise"]["description"]):
            variant = self.rng.choice(("upper", "comma", "descriptor"))
            if variant == "upper":
                text = text.upper()
            elif variant == "comma" and "," in text:
                text = "|".join(",".join(reversed(segment.split(","))) for segment in text.split("|"))
            else:
                text = f"{text} {self.rng.choice(self.data['names']['descriptors'])}"
        return self._text_noise(text)

    def _unique_number(self, factory):
        for _ in range(10000):
            value = factory()
            if value not in self.used_numbers:
                self.used_numbers.add(value)
                return value
        raise GenerationError("could not generate a unique document number")

    def _transport_number(self, mode):
        if mode == "1":
            return self._unique_number(lambda: f"BL{self.rng.randrange(10**10):010d}")
        return self._unique_number(lambda: f"AWB-{self.rng.randrange(1000):03d}-{self.rng.randrange(10**8):08d}")

    @staticmethod
    def _instrument_mode(payment_term):
        if payment_term in ("SFC", "UFC"):
            return "LC"
        if payment_term == "ADV":
            return "ADVANCE"
        return "CONTRACT_COLLECTION"

    def _build_shipments(self):
        counts = submission_counts(self.shipments)
        category_labels = quota_labels(
            self.shipments, self.data["sampling"]["category_weights"], CATEGORIES, self.rng,
        )
        party_config = self.data["parties"]
        exporters, skew = exporter_assignment(
            party_config["exporters"], self.shipments, party_config["top_fraction"],
            party_config["top_share"], self.rng,
        )
        start = date.fromisoformat(self.data["dates"]["start"])
        end = date.fromisoformat(self.data["dates"]["end"])
        days = (end - start).days + 1
        for index, (category, exporter_index) in enumerate(zip(category_labels, exporters), 1):
            exporter = self.parties["exporter"][exporter_index]
            importer = self.rng.choice(self.parties["importer"])
            shipment_date = start + timedelta(days=self.rng.randrange(days))
            dates = self.data["dates"]
            lead = round_half_up(self.rng.lognormvariate(math.log(float(dates["lead_median"])), float(dates["lead_sigma"])))
            lead = min(max(lead, dates["lead_bounds"][0]), dates["lead_bounds"][1])
            order_date = shipment_date - timedelta(days=lead)
            invoice_date = shipment_date - timedelta(days=self.rng.randint(*dates["invoice_offset"]))
            gd_date = invoice_date + timedelta(days=self.rng.randint(0, (shipment_date - invoice_date).days))
            docs_lodged_date = shipment_date + timedelta(days=self.rng.randint(*dates["lodgment_offset"]))
            deadline = shipment_date + timedelta(days=self.rng.randint(*dates["deadline_offset"]))
            payment_options = {
                term: weight for term, weight in self.data["sampling"]["payment_weights"].items()
                if term in ("OA", "WP") or self._instrument_mode(term) in exporter["allowed_payment_modes"]
            }
            if not payment_options:
                raise GenerationError(f"exporter {exporter['party_id']} has no compatible payment terms")
            payment_term = weighted_choice(self.rng, payment_options)
            if payment_term in ("ADV", "WP"):
                realization_due_date = None
            else:
                limit = dates["due_limits"][payment_term]
                lower = round_half_up(Decimal(limit) * Decimal(str(dates["due_fraction"])))
                realization_due_date = shipment_date + timedelta(days=self.rng.randint(lower, limit))

            sampling = self.data["sampling"]
            coupling = sampling["coupling"]
            if category in coupling["textile_categories"]:
                allowed = coupling["textile_destinations"]
                destination = weighted_choice(self.rng, {key: sampling["destination_weights"][key] for key in allowed})
            elif category in coupling["bulk_categories"]:
                allowed = coupling["bulk_destinations"]
                destination = weighted_choice(self.rng, {key: sampling["destination_weights"][key] for key in allowed})
            else:
                destination = weighted_choice(self.rng, sampling["destination_weights"])
            if destination != importer["country"]:
                importers = [party for party in self.parties["importer"] if party["country"] == destination]
                importer = self.rng.choice(importers)
            transport_mode = "1" if category in ("non-basmati rice", "basmati rice", "petroleum products") else weighted_choice(self.rng, sampling["transport_weights"])
            port_of_loading = weighted_choice(self.rng, sampling["loading_ports"][transport_mode])
            foreign_ports = self.data["catalogues"]["foreign_ports"][destination]
            port_of_discharge = self.rng.choice(foreign_ports["sea" if transport_mode == "1" else "air"])
            currency = weighted_choice(self.rng, sampling["currencies"][destination])
            incoterm = weighted_choice(self.rng, sampling["incoterm_weights"])
            relationship = weighted_choice(self.rng, party_config["relationship"])
            bank = self.rng.choice(self.banks)

            shipment_id = f"SHP{index:06d}"
            family_id = f"FAM{index:06d}"
            order_no = f"PO-{index:06d}"
            pl_no = f"PL-{index:06d}"
            gd_no = f"GD-{shipment_date.year}-{index:07d}"
            invoice_no = f"INV-{exporter_index + 1:04d}-{shipment_date.year}-{index:06d}"
            transport_no = self._transport_number(transport_mode)
            vessel = f"MV {self.rng.choice(self.data['names']['vessels'])}" if transport_mode == "1" else f"{self.data['names']['flight_prefix']}{self.rng.randrange(1000):03d}"
            container = None
            if transport_mode == "1":
                container = "".join(self.rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(4)) + f"{self.rng.randrange(10**7):07d}"

            catalogue = self.data["catalogues"]["hs_by_category"][category]
            line_weights = capped_line_weights(self.data["lines"]["weights"], len(catalogue))
            n_lines = int(weighted_choice(self.rng, line_weights))
            selected = self.rng.sample(catalogue, n_lines)
            qp = sampling["quantity_price"][category]
            templates = []
            for entry in selected:
                quantity = Decimal(round_half_up(self.rng.lognormvariate(
                    math.log(float(qp["qty_median"])), float(qp["qty_sigma"]),
                )))
                step = Decimal(qp["step"])
                quantity = max(step, (quantity / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step)
                usd_price = Decimal(str(self.rng.lognormvariate(
                    math.log(float(qp["price_median"])), float(qp["price_sigma"]),
                )))
                price = (usd_price * Decimal(str(self.data["fx_rates"][currency]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if price < Decimal(str(self.data["mechanics"]["minimum_price"])):
                    price = Decimal(str(self.data["mechanics"]["minimum_price"]))
                total = (quantity * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                templates.append({
                    "hs_code": entry["code"], "description": entry["description"],
                    "qty": quantity, "unit": qp["unit"], "unit_price": price, "line_total": total,
                })
            true_qty = sum((line["qty"] for line in templates), Decimal(0))
            true_value = sum((line["line_total"] for line in templates), Decimal(0))
            package = self.data["packaging"]["parameters"][category]
            net_weight = (true_qty * Decimal(str(package["kg_per_unit"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            multiplier = self.rng.uniform(*map(float, self.data["packaging"]["gross_multiplier"]))
            gross_weight = (net_weight * Decimal(str(multiplier))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            packages_count = math.ceil(true_qty / Decimal(str(package["units_per_package"])))
            freight = Decimal(0)
            insurance = Decimal(0)
            charges = self.data["charges"]
            if incoterm in charges["freight_incoterms"]:
                freight = (true_value * Decimal(str(self.rng.uniform(*map(float, charges["freight_fraction"]))))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if incoterm in charges["insurance_incoterms"]:
                insurance = (true_value * Decimal(str(self.rng.uniform(*map(float, charges["insurance_fraction"]))))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            shipment = {
                "shipment_id": shipment_id, "family_id": family_id,
                "exporter_id": exporter["party_id"], "importer_id": importer["party_id"],
                "commodity_category": category, "true_qty": true_qty, "true_value": true_value,
                "currency": currency, "incoterm": incoterm, "payment_term": payment_term,
                "port_of_loading": port_of_loading, "port_of_discharge": port_of_discharge,
                "destination_country": destination, "order_date": order_date,
                "invoice_date": invoice_date, "shipment_date": shipment_date,
                "lead_time_days": lead, "realization_due_date": realization_due_date,
                "docs_lodged_date": docs_lodged_date, "relationship": relationship,
                "transport_mode": transport_mode,
            }
            self.rows["shipments"].append(shipment)

            order_seller = self._printed_name(exporter, "exporter")
            order_buyer = self._printed_name(importer, "importer")
            order = {
                "order_id": f"ORD{index:06d}", "shipment_id": shipment_id, "order_no": order_no,
                "order_date": self._format_date(order_date), "seller": order_seller, "buyer": order_buyer,
                "payment_due_date": self._format_date(realization_due_date) if realization_due_date else None,
                "lead_time_days": lead, "shipment_deadline": self._format_date(deadline),
                "minimum_order_quantity": None, "incoterm": incoterm,
                "payment_term": payment_term, "currency": currency,
                "lc_no": self._unique_number(lambda: f"LC-{self.rng.randrange(10**8):08d}") if payment_term in ("SFC", "UFC") else None,
            }
            self.rows["orders"].append(order)
            self._add_lines(shipment_id, None, "order", order_no, templates)

            packing_seller = self._printed_name(exporter, "exporter")
            packing_buyer = self._printed_name(importer, "importer")
            packing = {
                "packing_list_id": f"PACK{index:06d}", "shipment_id": shipment_id,
                "pl_no": pl_no, "invoice_no": invoice_no, "pl_date": self._format_date(invoice_date),
                "packages_count": packages_count, "net_weight": self._weight(net_weight),
                "total_weight": self._weight(gross_weight), "package_type": package["package_type"],
                "dimensions": self.data["packaging"]["dimensions"][package["package_type"]],
                "packaging_instructions": f"{packages_count} {package['package_type']} packages",
                "markings": f"{invoice_no} 1-{packages_count}",
                "seller_reference": packing_seller, "buyer_reference": packing_buyer,
                "transporter_reference": vessel,
            }
            self.rows["packing_lists"].append(packing)
            self._add_lines(shipment_id, None, "packing_list", pl_no, templates)

            transport = {
                "transport_doc_id": f"TRANS{index:06d}", "shipment_id": shipment_id,
                "doc_kind": "BL" if transport_mode == "1" else "AWB", "bl_no": transport_no,
                "bl_date": self._format_date(shipment_date), "transport_mode": transport_mode,
                "shipper": self._printed_name(exporter, "exporter"),
                "consignee": self._printed_name(importer, "importer"),
                "destination_country": destination, "port_of_loading": port_of_loading,
                "port_of_discharge": port_of_discharge, "vessel_or_flight": vessel,
                "packages_count": packages_count, "gross_weight": self._weight(gross_weight),
                "container_no": container,
            }
            self.rows["transport_docs"].append(transport)

            fi_number = None
            fi_row = None
            if payment_term not in ("OA", "WP"):
                self.fi_serials[bank["acronym"]] += 1
                fi_serial = self.fi_serials[bank["acronym"]]
                issue_date = order_date + timedelta(days=self.rng.randint(*dates["issue_offset"]))
                validity = shipment_date + timedelta(days=self.rng.randint(*dates["validity_offset"]))
                fi_number = f"{bank['acronym']}-EXP{fi_serial:06d}-{issue_date:%d%m%Y}"
                mode = self._instrument_mode(payment_term)
                fi_row = {
                    "fi_id": f"FI{index:06d}", "shipment_id": shipment_id, "number": fi_number,
                    "issue_date": self._format_date(issue_date), "value": self._money(true_value),
                    "quantity": str(true_qty), "price": None, "validity": self._format_date(validity),
                    "payment_mode": mode, "bank_id": bank["bank_id"],
                }
                self.rows["financial_instruments"].append(fi_row)

            declaration = {
                "declaration_id": f"DECL{index:06d}", "shipment_id": shipment_id,
                "gd_no": gd_no, "gd_date": self._format_date(gd_date), "declaration_type": "export",
                "transport_mode": transport_mode, "bl_no": transport_no,
                "bl_date": self._format_date(shipment_date), "port_of_shipment": port_of_loading,
                "destination_country": destination, "packages_count": packages_count,
                "package_type": package["package_type"],
                "consignor": self._printed_name(exporter, "exporter"),
                "consignee": self._printed_name(importer, "importer"),
                "invoice_no": invoice_no, "gross_weight": self._weight(gross_weight),
                "freight_value": self._money(freight), "insurance_value": self._money(insurance),
                "other_charges": self._money(Decimal(str(self.data["charges"]["other_charges"]))),
                "total_qty": str(true_qty), "total_value": self._money(true_value),
                "fi_number": fi_number,
            }
            self.rows["declarations"].append(declaration)
            self._add_lines(shipment_id, None, "declaration", gd_no, templates)

            invoice_seller = self._printed_name(exporter, "exporter")
            invoice_buyer = self._printed_name(importer, "importer")
            invoice_id = self._invoice_id()
            submission_id = self._submission_id()
            invoice = {
                "invoice_id": invoice_id, "submission_id": submission_id, "shipment_id": shipment_id,
                "invoice_no": invoice_no, "invoice_date": self._format_date(invoice_date),
                "seller": invoice_seller, "buyer": invoice_buyer,
                "final_recipient_name": invoice_buyer,
                "final_recipient_address": importer["address"],
                "final_recipient_contact": importer["contact"],
                "order_no": order_no, "po_date": self._format_date(order_date),
                "incoterm": incoterm, "country_of_origin": "PAK",
                "port_of_loading": port_of_loading, "port_of_destination": port_of_discharge,
                "total_value": self._money(true_value), "payment_term": payment_term,
                "weight": self._weight(gross_weight), "reason_for_export": None,
                "currency": currency, "number_of_goods": str(true_qty),
            }
            submission = {
                "submission_id": submission_id, "shipment_id": shipment_id, "invoice_id": invoice_id,
                "submitted_bank_id": bank["bank_id"], "submission_date": self._format_date(invoice_date),
                "is_base": 1,
            }
            invoice_lines = self._add_lines(shipment_id, submission_id, "invoice", invoice_no, templates)
            self.rows["invoices"].append(invoice)
            self.rows["submissions"].append(submission)
            self.base_records.append({
                "shipment": shipment, "invoice": invoice, "submission": submission,
                "invoice_lines": invoice_lines, "templates": templates,
                "invoice_row_index": len(self.rows["invoices"]) - 1,
                "line_row_indices": tuple(range(len(self.rows["line_items"]) - len(invoice_lines), len(self.rows["line_items"]))),
            })
        self.report["exporter_skew"] = skew
        self.report["base_expected_counts"] = counts

    def _add_lines(self, shipment_id, submission_id, doc_type, doc_id, templates):
        rows = []
        for line_no, template in enumerate(templates, 1):
            row = {
                "line_id": self._line_id(), "shipment_id": shipment_id, "submission_id": submission_id,
                "doc_type": doc_type, "doc_id": doc_id, "line_no": line_no,
                "hs_code": template["hs_code"], "description": self._description_noise(template["description"]),
                "qty": str(template["qty"]), "unit": template["unit"],
                "unit_price": self._money(template["unit_price"]),
                "line_total": self._money(template["line_total"]),
            }
            rows.append(row)
            self.rows["line_items"].append(row)
        return rows

    def _apply_alterations(self):
        altered_count = submission_counts(self.shipments)["altered"]
        type_counts = quota_labels(altered_count, {key: 1 for key in ALTERATIONS}, ALTERATIONS, self.rng)
        indices = self.rng.sample(range(len(self.base_records)), altered_count)
        for index, mutation_type in zip(indices, type_counts):
            record = self.base_records[index]
            invoice, lines, changes, change_percent, forced_min_step = self._mutate_with_retries(record, mutation_type)
            record["invoice"] = invoice
            record["invoice_lines"] = lines
            record["alteration_type"] = mutation_type
            self.rows["invoices"][record["invoice_row_index"]] = invoice
            for row_index, line in zip(record["line_row_indices"], lines):
                self.rows["line_items"][row_index] = line
            self._log(invoice["invoice_id"], mutation_type, changes, change_percent, forced_min_step)

    def _mutate_with_retries(self, record, mutation_type):
        last_error = None
        for _ in range(self.data["mutations"]["retries"]):
            invoice = deepcopy(record["invoice"])
            lines = deepcopy(record["invoice_lines"])
            try:
                result = getattr(self, "_mutate_" + mutation_type)(record, invoice, lines)
                if isinstance(result, tuple):
                    changes, change_percent, forced_min_step = result
                else:
                    changes, change_percent, forced_min_step = result, None, False
                if not changes:
                    raise ValueError("mutation produced no change")
                return invoice, lines, changes, change_percent, forced_min_step
            except (ValueError, GenerationError) as exc:
                last_error = exc
        raise GenerationError(f"{mutation_type} failed after retries: {last_error}")

    def _recompute_invoice(self, invoice, lines):
        total = sum((self.normalizer.amount(line["line_total"]) for line in lines), Decimal(0))
        quantity = sum((self.normalizer.quantity(line["qty"]) for line in lines), Decimal(0))
        invoice["total_value"] = self._money(total)
        invoice["number_of_goods"] = str(quantity)

    def _mutate_amount_changed(self, record, invoice, lines):
        config = self.data["mutations"]
        increase = self.rng.random() < float(config["amount_increase_probability"])
        subtle = self.rng.random() < float(config["subtle_probability"])
        bounds = config["amount_subtle_percent"] if subtle else (config["amount_increase_percent"] if increase else config["amount_decrease_percent"])
        minimum_price = Decimal(str(self.data["mechanics"]["minimum_price"]))
        for line in self.rng.sample(lines, len(lines)):
            old_price = self.normalizer.amount(line["unit_price"])
            percent = Decimal(str(loguniform(self.rng, *bounds)))
            new_price = (old_price * (Decimal(1) + percent / 100 if increase else Decimal(1) - percent / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if new_price == old_price:
                continue
            if new_price < minimum_price:
                raise ValueError("invalid mutated price")
            return self._apply_amount_change(invoice, lines, line, old_price, new_price, False)

        line = max(lines, key=lambda candidate: self.normalizer.quantity(candidate["qty"]))
        old_price = self.normalizer.amount(line["unit_price"])
        if not increase and old_price <= minimum_price:
            increase = True
        new_price = old_price + Decimal("0.01") if increase else old_price - Decimal("0.01")
        return self._apply_amount_change(invoice, lines, line, old_price, new_price, True)

    def _apply_amount_change(self, invoice, lines, line, old_price, new_price, forced_min_step):
        quantity = self.normalizer.quantity(line["qty"])
        new_line_total = (quantity * new_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        old_total = self.normalizer.amount(invoice["total_value"])
        old_line_total = self.normalizer.amount(line["line_total"])
        line["unit_price"] = self._money(new_price)
        line["line_total"] = self._money(new_line_total)
        self._recompute_invoice(invoice, lines)
        change_percent = (new_price - old_price) * 100 / old_price
        changes = [
            ("unit_price", str(old_price), str(new_price)),
            ("line_total", str(old_line_total), str(new_line_total)),
            ("total_value", str(old_total), str(self.normalizer.amount(invoice["total_value"]))),
        ]
        return changes, str(change_percent), forced_min_step

    def _mutate_quantity_changed(self, record, invoice, lines):
        config = self.data["mutations"]
        increase = self.rng.random() < float(config["quantity_increase_probability"])
        subtle = self.rng.random() < float(config["subtle_probability"])
        bounds = config["quantity_subtle_percent"] if subtle else config["quantity_percent"]
        step = Decimal(self.data["sampling"]["quantity_price"][record["shipment"]["commodity_category"]]["step"])
        for line in self.rng.sample(lines, len(lines)):
            old_quantity = self.normalizer.quantity(line["qty"])
            percent = Decimal(str(loguniform(self.rng, *bounds)))
            raw = old_quantity * (Decimal(1) + percent / 100 if increase else Decimal(1) - percent / 100)
            new_quantity = max(step, (raw / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step)
            if new_quantity == old_quantity:
                continue
            return self._apply_quantity_change(invoice, lines, line, old_quantity, new_quantity, False)

        line = max(lines, key=lambda candidate: self.normalizer.amount(candidate["unit_price"]))
        old_quantity = self.normalizer.quantity(line["qty"])
        if not increase and old_quantity <= step:
            increase = True
        new_quantity = old_quantity + step if increase else old_quantity - step
        return self._apply_quantity_change(invoice, lines, line, old_quantity, new_quantity, True)

    def _apply_quantity_change(self, invoice, lines, line, old_quantity, new_quantity, forced_min_step):
        price = self.normalizer.amount(line["unit_price"])
        new_line_total = (new_quantity * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        old_line_total = self.normalizer.amount(line["line_total"])
        line["qty"] = str(new_quantity)
        line["line_total"] = self._money(new_line_total)
        old_total = self.normalizer.amount(invoice["total_value"])
        old_goods = self.normalizer.quantity(invoice["number_of_goods"])
        self._recompute_invoice(invoice, lines)
        change_percent = (new_quantity - old_quantity) * 100 / old_quantity
        changes = [
            ("qty", str(old_quantity), str(new_quantity)),
            ("line_total", str(old_line_total), str(new_line_total)),
            ("total_value", str(old_total), str(self.normalizer.amount(invoice["total_value"]))),
            ("number_of_goods", str(old_goods), str(self.normalizer.quantity(invoice["number_of_goods"]))),
        ]
        return changes, str(change_percent), forced_min_step

    def _mutate_item_changed(self, record, invoice, lines):
        line = self.rng.choice(lines)
        category = record["shipment"]["commodity_category"]
        same = self.rng.random() < float(self.data["mutations"]["same_category_probability"])
        if same:
            choices = [row for row in self.data["catalogues"]["hs_by_category"][category] if row["code"] != line["hs_code"]]
        else:
            other = self.rng.choice([value for value in CATEGORIES if value != category])
            choices = self.data["catalogues"]["hs_by_category"][other]
        if not choices:
            raise ValueError("no alternative catalogue entry is available")
        entry = self.rng.choice(choices)
        if self.normalizer.code(entry["code"]) == self.normalizer.code(line["hs_code"]):
            raise ValueError("item code did not change")
        if self.normalizer.description(entry["description"]) == self.normalizer.description(line["description"]):
            raise ValueError("item description did not change")
        old_code, old_description = line["hs_code"], line["description"]
        line["hs_code"] = entry["code"]
        line["description"] = self._description_noise(entry["description"])
        if self.normalizer.description(line["description"]) == self.normalizer.description(old_description):
            raise ValueError("item description mutation was normalized away")
        return [("hs_code", old_code, entry["code"]), ("description", old_description, line["description"])]

    def _mutate_date_order_broken(self, record, invoice, lines):
        shipment = record["shipment"]
        offset = self.rng.randint(*self.data["mutations"]["date_offset"])
        if self.rng.random() < float(self.data["mutations"]["after_shipment_probability"]):
            new_date = shipment["shipment_date"] + timedelta(days=offset)
        else:
            new_date = shipment["order_date"] - timedelta(days=offset)
        old = invoice["invoice_date"]
        if self.normalizer.date(old) == new_date:
            raise ValueError("date did not change")
        invoice["invoice_date"] = self._format_date(new_date)
        return [("invoice_date", self.normalizer.date(old).isoformat(), new_date.isoformat())]

    def _edit_letters(self, canonical):
        names = self.data["names"]
        suffix = names["exporter_suffix"] if canonical["role"] == "exporter" else names["importer_suffixes"][canonical["country"]]
        base = canonical["name"][:-len(suffix)]
        positions = [index for index, char in enumerate(base) if char.isalpha()]
        edits = self.rng.randint(*self.data["mutations"]["character_edits"])
        for position in self.rng.sample(positions, min(edits, len(positions))):
            choices = [char for char in "abcdefghijklmnopqrstuvwxyz" if char != base[position].casefold()]
            replacement = self.rng.choice(choices)
            base = base[:position] + replacement + base[position + 1:]
        return f"{base}{suffix}"

    def _mutate_party_name_changed(self, record, invoice, lines):
        role = self.rng.choice(("exporter", "importer"))
        field = "seller" if role == "exporter" else "buyer"
        old = invoice[field]
        old_address = invoice["final_recipient_address"]
        old_contact = invoice["final_recipient_contact"]
        if self.rng.random() < float(self.data["mutations"]["canonical_party_probability"]):
            current = record["shipment"]["exporter_id" if role == "exporter" else "importer_id"]
            choices = [party for party in self.parties[role] if party["party_id"] != current]
            party = self.rng.choice(choices)
            new = self._printed_name(party, role)
            address, contact = party["address"], party["contact"]
        else:
            current_id = record["shipment"]["exporter_id" if role == "exporter" else "importer_id"]
            canonical = next(party for party in self.parties[role] if party["party_id"] == current_id)
            new = self._text_noise(self._edit_letters(canonical))
            address, contact = invoice["final_recipient_address"], invoice["final_recipient_contact"]
        if self.normalizer.name(new) == self.normalizer.name(old):
            raise ValueError("party mutation was normalized away")
        invoice[field] = new
        changes = [(field, old, new)]
        if role == "importer":
            invoice["final_recipient_name"] = new
            invoice["final_recipient_address"] = address
            invoice["final_recipient_contact"] = contact
            changes.append(("final_recipient_name", old, new))
            if old_address != address:
                changes.append(("final_recipient_address", old_address, address))
            if old_contact != contact:
                changes.append(("final_recipient_contact", old_contact, contact))
        return changes

    def _change_invoice_digits(self, value):
        positions = [index for index, char in enumerate(value) if char.isdigit()]
        edits = self.rng.randint(*self.data["mutations"]["character_edits"])
        result = value
        for position in self.rng.sample(positions, min(edits, len(positions))):
            choices = [digit for digit in "0123456789" if digit != result[position]]
            result = result[:position] + self.rng.choice(choices) + result[position + 1:]
        return result

    def _mutate_invoice_no_changed(self, record, invoice, lines):
        old = invoice["invoice_no"]
        new = self._change_invoice_digits(old)
        if new == old:
            raise ValueError("invoice number did not change")
        invoice["invoice_no"] = new
        for line in lines:
            line["doc_id"] = new
        return [("invoice_no", old, new)]

    def _build_duplicates(self):
        duplicate_count = submission_counts(self.shipments)["duplicates"]
        config = self.data["duplicates"]
        types = quota_labels(duplicate_count, config["weights"], ("exact_copy", "near_copy", "other_bank_resubmission"), self.rng)
        near_count = types.count("near_copy")
        near_types = quota_labels(near_count, config["near_weights"], ("invoice_no", "total", "invoice_date"), self.rng)
        near_iter = iter(near_types)
        clean = [record for record in self.base_records if "alteration_type" not in record]
        for duplicate_type in types:
            original = self.rng.choice(clean)
            invoice = deepcopy(original["invoice"])
            lines = deepcopy(original["invoice_lines"])
            old_invoice_id = invoice["invoice_id"]
            invoice["invoice_id"] = self._invoice_id()
            invoice["submission_id"] = self._submission_id()
            submission_id = invoice["submission_id"]
            if duplicate_type == "other_bank_resubmission" or self.rng.random() >= float(config["same_bank_probability"]):
                choices = [bank for bank in self.banks if bank["bank_id"] != original["submission"]["submitted_bank_id"]]
                bank = self.rng.choice(choices)
            else:
                bank = next(bank for bank in self.banks if bank["bank_id"] == original["submission"]["submitted_bank_id"])
            arrival = self.normalizer.date(original["submission"]["submission_date"]) + timedelta(days=self.rng.randint(*config["arrival_offset"]))
            submission = {
                "submission_id": submission_id, "shipment_id": original["shipment"]["shipment_id"],
                "invoice_id": invoice["invoice_id"], "submitted_bank_id": bank["bank_id"],
                "submission_date": self._format_date(arrival), "is_base": 0,
            }
            for line in lines:
                line["line_id"] = self._line_id()
                line["submission_id"] = submission_id
                line["doc_id"] = invoice["invoice_no"]
            changes = []
            near_type = None
            if duplicate_type == "near_copy":
                near_type = next(near_iter)
                changes = self._near_copy(original, invoice, lines, near_type)
            self.rows["invoices"].append(invoice)
            self.rows["submissions"].append(submission)
            self.rows["line_items"].extend(lines)
            if changes:
                self._log(invoice["invoice_id"], "near_copy_" + near_type, changes)
            self.base_records.append({
                "shipment": original["shipment"], "invoice": invoice, "submission": submission,
                "invoice_lines": lines, "templates": original["templates"],
                "duplicate_type": duplicate_type, "near_type": near_type,
                "original_invoice_id": old_invoice_id,
            })

    def _near_copy(self, original, invoice, lines, near_type):
        if near_type == "invoice_no":
            old = invoice["invoice_no"]
            new = self._change_invoice_digits(old)
            if new == old:
                raise GenerationError("near-copy invoice number did not change")
            invoice["invoice_no"] = new
            for line in lines:
                line["doc_id"] = new
            return [("invoice_no", old, new)]
        if near_type == "total":
            config = self.data["duplicates"]
            last_error = None
            for _ in range(config.get("retries", self.data["mutations"]["retries"])):
                line = self.rng.choice(lines)
                old_price = self.normalizer.amount(line["unit_price"])
                percent = Decimal(str(self.rng.uniform(*map(float, config["total_percent"]))))
                new_price = (old_price * (Decimal(1) + percent / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                new_line_total = (self.normalizer.quantity(line["qty"]) * new_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                old_line_total = self.normalizer.amount(line["line_total"])
                if new_price != old_price and abs(new_line_total - old_line_total) >= Decimal("0.01"):
                    line["unit_price"] = self._money(new_price)
                    line["line_total"] = self._money(new_line_total)
                    old_total = self.normalizer.amount(invoice["total_value"])
                    self._recompute_invoice(invoice, lines)
                    return [
                        ("unit_price", str(old_price), str(new_price)),
                        ("line_total", str(old_line_total), str(new_line_total)),
                        ("total_value", str(old_total), str(self.normalizer.amount(invoice["total_value"]))),
                    ]
                last_error = "rounded near-copy total did not change by one minor unit"
            raise GenerationError(f"near-copy total failed: {last_error}")
        config = self.data["duplicates"]
        old = self.normalizer.date(invoice["invoice_date"])
        order = self.normalizer.date(original["shipment"]["order_date"])
        maximum = min(config["date_offset"][1], (old - order).days - 1)
        if maximum < config["date_offset"][0]:
            raise GenerationError("near-copy date has no valid earlier date")
        new = old - timedelta(days=self.rng.randint(config["date_offset"][0], maximum))
        invoice["invoice_date"] = self._format_date(new)
        return [("invoice_date", old.isoformat(), new.isoformat())]

    def _log(self, invoice_id, mutation_type, changes, change_percent=None, forced_min_step=False):
        primary_field = {
            "amount_changed": "unit_price",
            "quantity_changed": "qty",
        }.get(mutation_type)
        for field, old, new in changes:
            self.rows["mutation_log"].append({
                "invoice_id": invoice_id, "mutation_type": mutation_type,
                "field": field, "old": old, "new": new,
                "change_percent": change_percent if field == primary_field else None,
                "forced_min_step": forced_min_step,
            })

    def _build_splits_and_labels(self):
        held_out = set(self.data["split"]["held_out_types"])
        forced = [record["shipment"]["family_id"] for record in self.base_records if record.get("alteration_type") in held_out]
        families = [shipment["family_id"] for shipment in self.rows["shipments"]]
        split = family_splits(families, forced, self.data["split"]["proportions"], self.rng)
        self.family_split = split
        self.rows["split"] = [{"family_id": family, "split": label} for family, label in split.items()]
        for record in self.base_records:
            invoice = record["invoice"]
            altered = "alteration_type" in record
            duplicate = "duplicate_type" in record
            self.rows["labels"].append({
                "invoice_id": invoice["invoice_id"], "is_altered": "Y" if altered else "N",
                "alteration_type": record.get("alteration_type"),
                "is_duplicate": "Y" if duplicate else "N", "duplicate_type": record.get("duplicate_type"),
                "original_invoice_id": record.get("original_invoice_id"),
                "family_id": record["shipment"]["family_id"], "split": split[record["shipment"]["family_id"]],
                "is_synthetic": 0, "source_submission_id": None,
            })

    def _augment_development(self):
        rng = self.rng
        self.rng = random.Random(SYNTHETIC_SEED)
        sources = {
            split_name: sorted(
                (
                    record
                    for record in self.base_records
                    if "alteration_type" not in record
                    and "duplicate_type" not in record
                    and self.family_split[record["shipment"]["family_id"]] == split_name
                ),
                key=lambda record: record["submission"]["submission_id"],
            )
            for split_name in ("train", "val")
        }
        try:
            for split_name, clean_records in sources.items():
                copy_count = synthetic_copy_count(len(clean_records))
                source_count = len(SYNTHETIC_TYPES) * copy_count
                if source_count > len(clean_records):
                    raise GenerationError(
                        f"not enough clean {split_name} invoices for disjoint augmentation"
                    )
                selected = self.rng.sample(clean_records, source_count)
                selections = (
                    (
                        mutation_type,
                        selected[index * copy_count:(index + 1) * copy_count],
                    )
                    for index, mutation_type in enumerate(SYNTHETIC_TYPES)
                )
                used_sources = set()
                for mutation_type, selected_records in selections:
                    for source in selected_records:
                        source_submission_id = source["submission"]["submission_id"]
                        if source_submission_id in used_sources:
                            raise AssertionError(
                                "synthetic alteration source invoices must be disjoint"
                            )
                        used_sources.add(source_submission_id)
                        self._add_synthetic_submission(source, mutation_type)
        finally:
            self.rng = rng

    def _add_synthetic_submission(self, source, mutation_type):
        invoice = deepcopy(source["invoice"])
        invoice["invoice_id"] = self._invoice_id()
        invoice["submission_id"] = self._submission_id()
        submission = deepcopy(source["submission"])
        submission.update(
            {
                "submission_id": invoice["submission_id"],
                "invoice_id": invoice["invoice_id"],
                "is_base": 0,
            }
        )
        lines = deepcopy(source["invoice_lines"])
        for line in lines:
            line["line_id"] = self._line_id()
            line["submission_id"] = submission["submission_id"]
            line["doc_id"] = invoice["invoice_no"]

        mutation_source = {
            "shipment": source["shipment"],
            "submission": submission,
            "invoice": invoice,
            "invoice_lines": lines,
            "templates": source["templates"],
        }
        invoice, lines, changes, change_percent, forced_min_step = (
            self._mutate_with_retries(mutation_source, mutation_type)
        )
        record = {
            **mutation_source,
            "invoice": invoice,
            "invoice_lines": lines,
            "alteration_type": mutation_type,
            "is_synthetic": 1,
            "source_submission_id": source["submission"]["submission_id"],
            "original_invoice_id": source["invoice"]["invoice_id"],
        }
        self.rows["invoices"].append(invoice)
        self.rows["submissions"].append(submission)
        self.rows["line_items"].extend(lines)
        self.base_records.append(record)
        self._log(
            invoice["invoice_id"],
            mutation_type,
            changes,
            change_percent,
            forced_min_step,
        )
        self.rows["labels"].append(
            {
                "invoice_id": invoice["invoice_id"],
                "is_altered": "Y",
                "alteration_type": mutation_type,
                "is_duplicate": "N",
                "duplicate_type": None,
                "original_invoice_id": source["invoice"]["invoice_id"],
                "family_id": source["shipment"]["family_id"],
                "split": self.family_split[source["shipment"]["family_id"]],
                "is_synthetic": 1,
                "source_submission_id": source["submission"]["submission_id"],
            }
        )

    def _build_report(self):
        labels = self.rows["labels"]
        shipments = self.rows["shipments"]
        payment_weights = self.data["sampling"]["payment_weights"]
        total_payment_weight = sum((Decimal(str(weight)) for weight in payment_weights.values()), Decimal(0))
        payment_counts = Counter(row["payment_term"] for row in shipments)
        payment_term_mix = {
            term: {
                "configured_normalized_weight_percent": float(Decimal(str(weight)) * 100 / total_payment_weight),
                "achieved_count": payment_counts[term],
                "achieved_share_percent": payment_counts[term] * 100 / self.shipments,
            }
            for term, weight in payment_weights.items()
        }
        forced_invoice_ids = {
            row["invoice_id"] for row in self.rows["mutation_log"]
            if row["forced_min_step"] and row["mutation_type"] in ALTERATIONS
        }
        forced_min_step_counts = {
            mutation_type: sum(
                row["invoice_id"] in forced_invoice_ids and row["mutation_type"] == mutation_type
                for row in self.rows["mutation_log"]
                if row["field"] in ("unit_price", "qty")
            )
            for mutation_type in ALTERATIONS
        }
        shipments_with_instrument = len(self.rows["financial_instruments"])
        invoice_lines = Counter(
            line["submission_id"] for line in self.rows["line_items"] if line["doc_type"] == "invoice"
        )
        synthetic_labels = [row for row in labels if row["is_synthetic"]]
        self.report.update({
            "seed": self.config.seed,
            "base_shipments": self.shipments,
            "submissions": len(labels),
            "accepted_placeholder_inputs": {
                "sampling.quantity_price": {
                    "provenance": self.config.provenance["sampling.quantity_price"],
                    "values": self.data["sampling"]["quantity_price"],
                },
                "fx_rates": {
                    "provenance": self.config.provenance["fx_rates"],
                    "values": self.data["fx_rates"],
                },
            },
            "clean": sum(row["is_altered"] == "N" and row["is_duplicate"] == "N" for row in labels),
            "altered": sum(row["is_altered"] == "Y" for row in labels),
            "duplicates": sum(row["is_duplicate"] == "Y" for row in labels),
            "synthetic": {
                "seed": SYNTHETIC_SEED,
                "clean_fraction_per_type": "0.03",
                "total": len(synthetic_labels),
                "by_type": dict(Counter(row["alteration_type"] for row in synthetic_labels)),
                "by_split": dict(Counter(row["split"] for row in synthetic_labels)),
            },
            "expected_counts": {
                "base_submissions": self.report["base_expected_counts"]["submissions"],
                "submissions": len(labels),
                "clean": sum(
                    row["is_altered"] == "N" and row["is_duplicate"] == "N"
                    for row in labels
                ),
                "altered": sum(row["is_altered"] == "Y" for row in labels),
                "duplicates": sum(row["is_duplicate"] == "Y" for row in labels),
                "synthetic": len(synthetic_labels),
            },
            "category_counts": dict(Counter(row["commodity_category"] for row in shipments)),
            "alteration_counts": dict(Counter(row["alteration_type"] for row in labels if row["alteration_type"])),
            "forced_min_step_counts": forced_min_step_counts,
            "duplicate_counts": dict(Counter(row["duplicate_type"] for row in labels if row["duplicate_type"])),
            "payment_term_mix": payment_term_mix,
            "shipments_with_financial_instrument": shipments_with_instrument,
            "financial_instrument_share": shipments_with_instrument / self.shipments,
            "family_split_counts": dict(Counter(row["split"] for row in self.rows["split"])),
            "submission_split_counts": dict(Counter(row["split"] for row in labels)),
            "shared_rice_code_pool": (
                {row["code"] for row in self.data["catalogues"]["hs_by_category"]["non-basmati rice"]}
                == {row["code"] for row in self.data["catalogues"]["hs_by_category"]["basmati rice"]}
            ),
            "catalogue_counts": {
                category: len(rows) for category, rows in self.data["catalogues"]["hs_by_category"].items()
            },
            "line_counts": dict(Counter(invoice_lines[record["invoice"]["submission_id"]] for record in self.base_records)),
            "table_counts": {table: len(rows) for table, rows in self.rows.items()},
        })
