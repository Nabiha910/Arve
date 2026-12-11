"""Explicit provenance, typed owner inputs and a no-I/O preflight boundary."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

CATEGORIES = (
    "knitwear", "readymade garments", "bed wear", "cotton cloth", "cotton yarn",
    "other made-up textile articles", "non-basmati rice", "basmati rice",
    "petroleum products", "leather goods", "surgical and sports goods",
)
ALTERATIONS = (
    "amount_changed", "quantity_changed", "item_changed", "date_order_broken",
    "party_name_changed", "invoice_no_changed",
)
COUNTRIES = ("USA", "GBR", "CHN", "DEU", "NLD", "ARE", "AR1", "ITA", "ESP", "FRA", "BEL", "SAU", "BGD", "TUR")
PROVENANCE = {"verified", "assumption", "placeholder", "design", "owner_input"}
UNITS = {"BARL", "CARA", "CM", "CCM", "CUF", "CUM", "CUY", "DOZ", "FT", "GALL", "G", "KG", "KM", "KWH", "L", "MW", "M", "MIL", "NO", "ON", "PAIR", "PT", "LBS", "QT", "SCEN", "SQF", "SKM", "SQM", "SQ", "THN", "THP", "MT", "YD", "ADMT", "SET", "LOGS"}


@dataclass(frozen=True)
class Finding:
    path: str
    message: str

    def as_dict(self):
        return {"path": self.path, "message": self.message}


class ConfigurationError(ValueError):
    def __init__(self, findings):
        self.findings = findings
        super().__init__("\n".join(f"{f.path}: {f.message}" for f in findings))


@dataclass
class ConfigDocument:
    data: dict
    provenance: dict
    errors: list


_BOUNDARY = object()


class ValidatedConfig:
    """Construct only through require_valid; callers receive defensive copies."""
    def __init__(self, token, document, shipments, seed):
        if token is not _BOUNDARY:
            raise TypeError("Use require_valid before generation")
        self._data = deepcopy(document.data)
        self._provenance = deepcopy(document.provenance)
        self.shipments = shipments
        self.seed = seed

    @property
    def data(self):
        return deepcopy(self._data)

    @property
    def provenance(self):
        return deepcopy(self._provenance)


def unwrap(raw):
    provenance, errors = {}, []

    def walk(node, path, inherited=None):
        if isinstance(node, dict) and ("provenance" in node or "value" in node):
            if set(node) != {"provenance", "value"}:
                errors.append(Finding(path, "value wrappers require exactly provenance and value"))
            inherited = node.get("provenance")
            if inherited not in PROVENANCE:
                errors.append(Finding(path, "invalid provenance; PCT extraction belongs in source_provenance"))
            return walk(node.get("value"), path, inherited)
        if inherited:
            provenance[path] = inherited
        if isinstance(node, dict):
            return {str(k): walk(v, f"{path}.{k}" if path else str(k), inherited) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, f"{path}[{i}]", inherited) for i, v in enumerate(node)]
        if not inherited:
            errors.append(Finding(path, "explicit provenance is required"))
        return node

    data = walk(raw, "")
    if not isinstance(data, dict):
        errors.append(Finding("config", "expected a mapping"))
        data = {}
    return ConfigDocument(data, provenance, errors)


def load_config(path):
    # Lazy import keeps --help and package imports independent of dependencies.
    try:
        import yaml
    except ImportError as exc:
        raise ConfigurationError([Finding("dependency.PyYAML", "install this project's dependencies in a virtual environment")]) from exc

    class UniqueLoader(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in result:
                raise ValueError(f"duplicate YAML key {key!r} at line {key_node.start_mark.line + 1}")
            result[key] = loader.construct_object(value_node, deep=deep)
        return result

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    try:
        with Path(path).open(encoding="utf-8") as handle:
            loader = UniqueLoader(handle)
            try:
                raw = loader.get_single_data()
            finally:
                loader.dispose()
    except (OSError, ValueError, yaml.YAMLError, TypeError) as exc:
        raise ConfigurationError([Finding("config", str(exc))]) from exc
    return unwrap(raw)


def preflight(document, shipments=None, seed=None):
    """Collect errors without creating directories, reports, or datasets."""
    errors = list(document.errors)
    data = document.data

    def error(path, message):
        errors.append(Finding(path, message))

    def get(path):
        node = data
        for key in path.split("."):
            if not isinstance(node, dict) or key not in node:
                error(path, "required value is missing")
                return None
            node = node[key]
        return node

    def text(path):
        value = get(path)
        if not isinstance(value, str) or not value.strip():
            error(path, "must be a nonempty string")
            return ""
        return value

    def number(path, minimum=None, maximum=None, integer=False):
        value = get(path)
        try:
            if isinstance(value, bool):
                raise ValueError
            n = Decimal(str(value))
            if not n.is_finite() or (integer and (not isinstance(value, int) or n != n.to_integral_value())):
                raise ValueError
            if minimum is not None and n < Decimal(str(minimum)):
                raise ValueError
            if maximum is not None and n > Decimal(str(maximum)):
                raise ValueError
            return n
        except (InvalidOperation, ValueError, TypeError):
            error(path, f"requires a finite {'integer' if integer else 'number'} in range {minimum}..{maximum}")
            return None

    def sequence(path):
        value = get(path)
        if not isinstance(value, list) or not value or any(not isinstance(x, str) or not x.strip() for x in value):
            error(path, "requires a nonempty list of nonempty strings")
            return []
        if len(set(value)) != len(value):
            error(path, "duplicate list entries are not allowed")
        return value

    def weights(path, keys=None):
        value = get(path)
        if not isinstance(value, dict) or not value:
            error(path, "requires a nonempty weight mapping")
            return {}
        if keys is not None and set(value) != set(keys):
            error(path, f"expected exactly these options: {', '.join(keys)}")
        for key in value:
            number(f"{path}.{key}", minimum="0.000000001")
        return value

    def bounds(path, minimum=0, maximum=None, integer=False):
        value = get(path)
        if not isinstance(value, list) or len(value) != 2:
            error(path, "requires a two-element [minimum, maximum] list")
            return None
        try:
            a, b = [Decimal(str(x)) for x in value]
            if any(isinstance(x, bool) for x in value) or not a.is_finite() or not b.is_finite():
                raise ValueError
            if a < Decimal(str(minimum)) or b < a or (maximum is not None and b > Decimal(str(maximum))):
                raise ValueError
            if integer and any(not isinstance(x, int) for x in value):
                raise ValueError
            return a, b
        except (InvalidOperation, ValueError, TypeError):
            error(path, "invalid ordered numeric bounds")
            return None

    for path, expected in {
        "scope.schema_version": 1, "counts.base_shipments": 5000,
        "counts.smoke_shipments": 200,
        "counts.smoke_seed": 0, "counts.base_invoices_per_shipment": 1,
        "counts.allocation_policy": "exact_quotas", "counts.rounding_policy": "largest_remainder",
        "lines.cap_policy": "cap_and_renormalize", "dates.discounted_bill_policy": "unused",
        "mutations.types": list(ALTERATIONS), "mechanics.exporter_allocation": "top_group_exact_quota",
        "mechanics.bank_weights": "uniform", "mechanics.hs_weights": "uniform",
    }.items():
        if get(path) != expected:
            error(path, f"WP1 requires {expected!r}")
    if get("scope.form_e") is not False:
        error("scope.form_e", "unsupported: missing verified field catalogue, option mappings and Form-E generator/checker")
    if get("scope.registry") is not False:
        error("scope.registry", "registry is fully excluded from WP1")
    for key, expected in {"nonduplicate_share": ".95", "duplicate_share": ".05", "altered_share": ".10"}.items():
        if number(f"counts.{key}", 0, 1) != Decimal(expected):
            error(f"counts.{key}", f"addendum requires {expected}")
    authorized_runs = get("counts.authorized_runs")
    run_pairs = []
    if not isinstance(authorized_runs, list) or len(authorized_runs) != 2:
        error("counts.authorized_runs", "requires exactly two authorized (shipments, seed) pairs")
    else:
        for index, run in enumerate(authorized_runs):
            path = f"counts.authorized_runs[{index}]"
            if not isinstance(run, dict) or set(run) != {"shipments", "seed"}:
                error(path, "requires exactly shipments and seed")
                continue
            run_shipments, run_seed = run["shipments"], run["seed"]
            if type(run_shipments) is not int or run_shipments <= 0:
                error(path + ".shipments", "must be a positive integer")
                continue
            if type(run_seed) is not int or run_seed < 0:
                error(path + ".seed", "must be a nonnegative integer")
                continue
            run_pairs.append((run_shipments, run_seed))
        if len(set(run_pairs)) != len(run_pairs):
            error("counts.authorized_runs", "authorized run pairs must be unique")
    if document.provenance.get("counts.authorized_runs") != "owner_input":
        error("counts.authorized_runs", "requires owner_input provenance")
    expected_runs = {
        (get("counts.smoke_shipments"), get("counts.smoke_seed")),
        (get("counts.base_shipments"), 0),
    }
    if set(run_pairs) != expected_runs:
        error("counts.authorized_runs", "must contain exactly the completed smoke run and the authorized base run")
    if shipments is not None and type(shipments) is not int:
        error("run.shipments", "must be an integer")
    if seed is not None and type(seed) is not int:
        error("run.seed", "must be an integer")
    if (
        shipments is not None
        and seed is not None
        and type(shipments) is int
        and type(seed) is int
        and (shipments, seed) not in set(run_pairs)
    ):
        if shipments not in {run_shipments for run_shipments, _ in run_pairs}:
            error("run.shipments", "shipment count is not in the authorized run list")
        if seed not in {run_seed for run_shipments, run_seed in run_pairs if run_shipments == shipments}:
            error("run.seed", "seed is not authorized for this shipment count")
    weights("split.proportions", ("train", "val", "test"))
    for key, expected in {"train": ".6", "val": ".2", "test": ".2"}.items():
        if number(f"split.proportions.{key}", 0, 1) != Decimal(expected):
            error(f"split.proportions.{key}", f"requires {expected}")
    held = sequence("split.held_out_types")
    if len(held) != 2 or not set(held).issubset(ALTERATIONS):
        error("split.held_out_types", "select exactly two distinct alteration types")
    if document.provenance.get("split.held_out_types") != "owner_input":
        error("split.held_out_types", "requires owner_input provenance")
    for key in ("exporters", "importers"):
        number(f"parties.{key}", 2 if key == "exporters" else len(COUNTRIES), 100000, integer=True)
    for key in ("top_fraction", "top_share", "skew_tolerance"):
        number(f"parties.{key}", ".0001", ".9999")
    weights("parties.relationship", ("NRP", "AFF", "HOF"))
    sequence("parties.exporter_cities")
    weights("lines.weights", ("1", "2", "3", "4", "5"))
    weights("sampling.category_weights", CATEGORIES)
    weights("sampling.destination_weights", COUNTRIES)
    weights("sampling.payment_weights", ("OA", "DA", "SFC", "UFC", "ADV", "DP", "CAD", "WP"))
    weights("sampling.incoterm_weights", ("FOB", "CIF", "CFR", "FCA", "EXW", "DDP", "CIP", "CPT"))
    weights("sampling.transport_weights", ("1", "4"))
    weights("sampling.loading_ports.1", ("KEXP", "KPQE", "LDRY", "SDRY", "FDRY", "MDRY", "GDRY"))
    weights("sampling.loading_ports.4", ("KAFE", "LAFU", "IAFU", "PAFU", "RAFU"))
    for kind in ("textile", "bulk"):
        cats = sequence(f"sampling.coupling.{kind}_categories")
        countries = sequence(f"sampling.coupling.{kind}_destinations")
        if not set(cats).issubset(CATEGORIES) or not set(countries).issubset(COUNTRIES):
            error(f"sampling.coupling.{kind}", "contains unknown categories or countries")
    fx = get("fx_rates")
    if not isinstance(fx, dict) or set(fx) != {"USD", "EUR", "GBP", "AED", "SAR", "CNY"}:
        error("fx_rates", "requires exactly USD, EUR, GBP, AED, SAR, CNY; PKR is unused")
        fx = {}
    for currency in fx:
        number(f"fx_rates.{currency}", ".000000001")
    if type(get("sampling.confirmed_quantity_price")) is not bool:
        error("sampling.confirmed_quantity_price", "requires a boolean; placeholder false is smoke-allowed")
    for country in COUNTRIES:
        currencies = weights(f"sampling.currencies.{country}")
        if not set(currencies).issubset(fx):
            error(f"sampling.currencies.{country}", "currency has no permitted FX rate")
        for mode in ("sea", "air"):
            sequence(f"catalogues.foreign_ports.{country}.{mode}")
        text(f"names.importer_suffixes.{country}")
    bank_rows = get("catalogues.banks")
    if not isinstance(bank_rows, list) or len(bank_rows) < 2:
        error("catalogues.banks", "requires supplied design bank names and acronyms")
    elif any(not isinstance(b, dict) or not isinstance(b.get("name"), str) or not re.fullmatch(r"[A-Z]+", str(b.get("acronym", ""))) for b in bank_rows):
        error("catalogues.banks", "every bank needs a name and uppercase design acronym")
    elif len({b["acronym"] for b in bank_rows}) != len(bank_rows):
        error("catalogues.banks", "acronyms must be unique")
    catalogues = get("catalogues.hs_by_category")
    if not isinstance(catalogues, dict) or set(catalogues) != set(CATEGORIES):
        error("catalogues.hs_by_category", "eleven categories are required by the current addendum")
        catalogues = catalogues if isinstance(catalogues, dict) else {}
    if document.provenance.get("catalogues.hs_by_category") != "owner_input":
        error("catalogues.hs_by_category", "approved catalogue requires owner_input provenance")
    descriptions = {}
    for category in CATEGORIES:
        qp = f"sampling.quantity_price.{category}"
        unit = text(f"{qp}.unit")
        if unit not in UNITS:
            error(f"{qp}.unit", "unit is not in specification 03")
        for key in ("qty_median", "price_median"):
            number(f"{qp}.{key}", ".000001")
        for key in ("qty_sigma", "price_sigma"):
            number(f"{qp}.{key}", 0, 10)
        step = number(f"{qp}.step", 1, 100000, integer=True)
        if step != (25 if category in ("non-basmati rice", "basmati rice") else 1):
            error(f"{qp}.step", "whole units required; rice uses multiples of 25 MT")
        text(f"{qp}.sector")
        package = f"packaging.parameters.{category}"
        number(f"{package}.kg_per_unit", ".000001")
        number(f"{package}.units_per_package", ".000001")
        ptype = text(f"{package}.package_type")
        if ptype not in ("carton", "bale", "bag", "roll", "pallet", "drum"):
            error(f"{package}.package_type", "unsupported package type")
        else:
            text(f"packaging.dimensions.{ptype}")
        rows = catalogues.get(category)
        path = f"catalogues.hs_by_category.{category}"
        minimum_codes = 1 if category == "basmati rice" else 3
        if not isinstance(rows, list) or len(rows) < minimum_codes or (category == "basmati rice" and len(rows) != 1):
            requirement = "exactly 1" if category == "basmati rice" else "at least 3"
            error(path, f"supply {requirement} approved eight-digit PCT entries with description, unit, source and PDF page")
            continue
        codes = []
        for index, row in enumerate(rows):
            rp = f"{path}[{index}]"
            if not isinstance(row, dict):
                error(rp, "requires a catalogue entry mapping")
                continue
            code = row.get("code")
            if not isinstance(code, str) or not re.fullmatch(r"\d{8}", code):
                error(rp + ".code", "must be an eight-digit string, preserving leading zeros")
            codes.append(code)
            description = row.get("description")
            if not isinstance(description, str) or not description.strip():
                error(rp + ".description", "requires the sourced PCT description")
            else:
                if code in descriptions and descriptions[code] != description:
                    error(rp + ".description", "same code has conflicting source descriptions")
                if isinstance(code, str):
                    descriptions[code] = description
            if row.get("unit") != unit:
                error(rp + ".unit", "must match the category unit from 04")
            if row.get("source_provenance") != "extracted_from_PCT_FY2025-26" or row.get("source") != "Pakistan Customs Tariff FY 2025-26":
                error(rp + ".source", "requires extracted_from_PCT_FY2025-26 and Pakistan Customs Tariff FY 2025-26")
            if type(row.get("page")) is not int or row["page"] < 1:
                error(rp + ".page", "requires a positive PDF page number")
            if row.get("approved") is not True:
                error(rp + ".approved", "candidate extraction must be explicitly reviewed and approved")
        if len(set(str(c) for c in codes)) != len(codes):
            error(path, "HS codes must be distinct within a category")
    for key in ("exporter_words", "importer_words", "trade_words", "street_words", "vessels", "exporter_suffix_variants", "ltd_variants", "personal_variants", "descriptors"):
        sequence(f"names.{key}")
    importer_words = get("names.importer_words")
    trade_words = get("names.trade_words")
    importer_count = get("parties.importers")
    if (
        isinstance(importer_words, list)
        and isinstance(trade_words, list)
        and all(isinstance(word, str) and word for word in importer_words + trade_words)
        and type(importer_count) is int
    ):
        unique_words = set(importer_words)
        unique_trades = set(trade_words)
        capacity = len(unique_words) * max(0, len(unique_words) - 1) * len(unique_trades)
        if importer_count > capacity:
            error("names.importer_words", f"distinct two-word combinations and trade words provide only {capacity} unique importer names")
    text("names.flight_prefix")
    text("names.exporter_suffix")
    for key in ("suffix", "personal", "date", "amount", "description", "whitespace_case"):
        number(f"noise.{key}", 0, 1)
    for key in ("start", "end"):
        value = text(f"dates.{key}")
        try:
            date.fromisoformat(value)
        except ValueError:
            error(f"dates.{key}", "requires an ISO date")
    if get("dates.start") != "2025-07-01" or get("dates.end") != "2026-06-30":
        error("dates", "shipment window must be July 2025 through June 2026")
    number("dates.lead_median", 1)
    number("dates.lead_sigma", 0, 10)
    lead = bounds("dates.lead_bounds", 1, integer=True)
    issue = bounds("dates.issue_offset", 0, integer=True)
    invoice = bounds("dates.invoice_offset", 0, integer=True)
    if lead and issue and invoice and (lead[0] <= issue[1] or lead[0] <= invoice[1]):
        error("dates", "minimum lead must exceed FI issue and invoice offsets")
    for key in ("lodgment_offset", "validity_offset", "deadline_offset"):
        bounds(f"dates.{key}", 0, 14 if key != "validity_offset" else None, integer=True)
    number("dates.due_fraction", 0, 1)
    for term in ("SFC", "DP", "CAD", "UFC", "OA", "DA"):
        number(f"dates.due_limits.{term}", 1, 135, integer=True)
    if sequence("dates.formats") != ["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"]:
        error("dates.formats", "requires the three specified date formats in canonical-first order")
    for key in ("freight", "insurance"):
        terms = sequence(f"charges.{key}_incoterms")
        if not set(terms).issubset(("CFR", "CIF", "CPT", "CIP", "DDP")):
            error(f"charges.{key}_incoterms", "unsupported charged Incoterm")
        bounds(f"charges.{key}_fraction", 0, 1)
    if number("charges.other_charges", 0) != 0:
        error("charges.other_charges", "must be zero in v1")
    bounds("packaging.gross_multiplier", 1)
    if get("mutations.minor_unit_policy") != "numeric_only":
        error("mutations.minor_unit_policy", "requires numeric_only")
    if document.provenance.get("mutations.minor_unit_policy") != "design":
        error("mutations.minor_unit_policy", "requires design provenance")
    number("mutations.retries", 1, 20, integer=True)
    for key in ("subtle_probability", "amount_increase_probability", "quantity_increase_probability", "same_category_probability", "after_shipment_probability", "canonical_party_probability"):
        number(f"mutations.{key}", 0, 1)
    for key in ("amount_subtle_percent", "amount_increase_percent", "amount_decrease_percent", "quantity_subtle_percent", "quantity_percent"):
        bounds(f"mutations.{key}", ".000001", 90 if key == "amount_decrease_percent" else 300)
    bounds("mutations.date_offset", 1, 60, integer=True)
    bounds("mutations.character_edits", 1, 2, integer=True)
    weights("duplicates.weights", ("exact_copy", "near_copy", "other_bank_resubmission"))
    weights("duplicates.near_weights", ("invoice_no", "total", "invoice_date"))
    bounds("duplicates.arrival_offset", 1, 90, integer=True)
    bounds("duplicates.date_offset", 1, 10, integer=True)
    bounds("duplicates.total_percent", 1, 5)
    number("duplicates.same_bank_probability", 0, 1)
    bounds("mechanics.address_numbers", 1, integer=True)
    if number("mechanics.minimum_price", ".01") != Decimal(".01"):
        error("mechanics.minimum_price", "minor currency unit must be 0.01")
    if number("mechanics.quantity_minimum", 1, integer=True) != 1:
        error("mechanics.quantity_minimum", "minimum whole quantity must be 1")
    # Normalization must never collapse two different catalogue descriptions.
    if not errors:
        from .normalization import Normalizer
        try:
            Normalizer(data)
        except ValueError as exc:
            error("catalogues.hs_by_category", str(exc))
    return errors


def require_valid(document, shipments, seed):
    errors = preflight(document, shipments, seed)
    if errors:
        raise ConfigurationError(errors)
    return ValidatedConfig(_BOUNDARY, document, shipments, seed)
