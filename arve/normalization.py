"""Specification M3/K normalization shared by generation and validation."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
import re


class Normalizer:
    def __init__(self, data):
        self.formats = tuple(data["dates"]["formats"])
        names = data["names"]
        self.personal = tuple(names["personal_variants"])
        self.descriptors = tuple(names["descriptors"])
        aliases = {}

        def add(alias, token):
            words = re.findall(r"[A-Za-z]+", alias)
            if words:
                aliases[tuple(word.casefold() for word in words)] = token

        exporter_aliases = [names["exporter_suffix"], *names["exporter_suffix_variants"]]
        for alias in exporter_aliases:
            add(alias, "pvt ltd")
        for suffix in names["importer_suffixes"].values():
            add(suffix, " ".join(re.findall(r"[A-Za-z]+", suffix)).casefold())
            if suffix == "Ltd":
                for variant in names["ltd_variants"]:
                    add(variant, "ltd")
        self.suffix_aliases = sorted(
            ((words, token) for words, token in aliases.items()),
            key=lambda item: (-len(item[0]), -sum(len(word) for word in item[0]), item[0]),
        )
        self._check_catalogue(data["catalogues"]["hs_by_category"])

    @staticmethod
    def _words(text):
        return " ".join(re.findall(r"[A-Za-z]+", text)).casefold()

    def name(self, value):
        if value is None:
            return None
        text = " ".join(str(value).split()).casefold()
        for words, token in self.suffix_aliases:
            pattern = (
                r"(?<![a-z0-9])[^a-z0-9]*"
                + r"[^a-z0-9]*".join(re.escape(word) for word in words)
                + r"[^a-z0-9]*$"
            )
            text, count = re.subn(pattern, " " + token, text, flags=re.IGNORECASE)
            if count:
                break
        for variant in self.personal:
            text = re.sub(r"\b" + re.escape(variant) + r"\b", self.personal[0].casefold(), text, flags=re.IGNORECASE)
        return " ".join(text.split())

    def description(self, value):
        if value is None:
            return None
        text = " ".join(str(value).split()).casefold()
        for descriptor in self.descriptors:
            text = re.sub(r"(?<!\w)" + re.escape(descriptor) + r"(?!\w)", " ", text, flags=re.IGNORECASE)
        segments = []
        for segment in text.split("|"):
            chunks = [" ".join(chunk.split()) for chunk in segment.split(",") if chunk.strip()]
            segments.append(",".join(sorted(chunks)))
        return "|".join(segments)

    def date(self, value):
        if value is None or value == "":
            return None
        if hasattr(value, "date"):
            value = value.date()
        if hasattr(value, "isoformat") and not isinstance(value, str):
            return value
        text = str(value).strip()
        for fmt in self.formats:
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                pass
        raise ValueError(f"unparseable date {value!r}")

    @staticmethod
    def amount(value):
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise ValueError(f"invalid amount {value!r}")
        text = re.sub(r"[\s,]", "", str(value))
        try:
            number = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError(f"invalid amount {value!r}") from exc
        if not number.is_finite():
            raise ValueError(f"invalid amount {value!r}")
        return number

    @staticmethod
    def quantity(value):
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise ValueError(f"invalid quantity {value!r}")
        try:
            number = Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise ValueError(f"invalid quantity {value!r}") from exc
        if not number.is_finite():
            raise ValueError(f"invalid quantity {value!r}")
        return number

    weight = quantity

    @staticmethod
    def code(value):
        if value is None:
            return None
        text = str(value).strip()
        if not re.fullmatch(r"\d{8}", text):
            raise ValueError(f"invalid PCT code {value!r}")
        return text

    def _check_catalogue(self, catalogue):
        by_code = {}
        by_description = {}
        for rows in catalogue.values():
            for row in rows:
                code = self.code(row["code"])
                description = self.description(row["description"])
                if code in by_code and by_code[code] != description:
                    raise ValueError(f"catalogue code {code} has conflicting normalized descriptions")
                if description in by_description and by_description[description] != code:
                    raise ValueError("catalogue normalization collapses two different PCT descriptions")
                by_code[code] = description
                by_description[description] = code
