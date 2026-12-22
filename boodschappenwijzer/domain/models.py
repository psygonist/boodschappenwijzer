"""Typed domain objects for products, offers, and shopping baskets."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from typing import Any, Mapping


class BaseUnit(str, Enum):
    KILOGRAM = "kg"
    LITER = "l"
    PIECE = "stuk"


class Preference(str, Enum):
    CHEAPEST = "cheapest"
    BRAND = "brand"


@dataclass(frozen=True)
class CanonicalProduct:
    id: str
    name: str
    category: str
    base_unit: BaseUnit
    aliases: tuple[str, ...]
    attributes: Mapping[str, str] = field(default_factory=dict)
    strict_attributes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Promotion:
    price_per_package: Decimal
    valid_from: date
    valid_until: date
    terms: str
    minimum_packages: int = 1
    member_required: bool = False

    def __post_init__(self) -> None:
        if self.price_per_package < 0:
            raise ValueError("Promotion price cannot be negative")
        if self.valid_until < self.valid_from:
            raise ValueError("Promotion end date cannot precede its start date")
        if self.minimum_packages < 1:
            raise ValueError("Promotion minimum_packages must be positive")
        if not self.terms.strip():
            raise ValueError("Promotion terms must be described")


@dataclass(frozen=True)
class RetailerOffer:
    id: str
    retailer_id: str
    name: str
    package_size_text: str | None
    price_eur: Decimal | None
    price_status: str
    observation_date: date | None
    source: str
    retailer_product_id: str | None = None
    brand: str | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)
    promotion: Promotion | None = None
    product_url: str | None = None
    source_retrieved_at: str | None = None

    @classmethod
    def from_snapshot_record(cls, retailer_id: str, record: Mapping[str, Any]) -> RetailerOffer:
        raw_price = record.get("priceEUR")
        try:
            price = Decimal(str(raw_price)) if raw_price is not None else None
        except InvalidOperation:
            price = None
        raw_date = record.get("priceObservationDate")
        try:
            observed_at = date.fromisoformat(raw_date[:10]) if isinstance(raw_date, str) else None
        except ValueError:
            observed_at = None
        raw_attributes = record.get("attributes", {})
        attributes = raw_attributes if isinstance(raw_attributes, dict) else {}
        promotion = promotion_from_snapshot_record(record.get("promotion"))
        return cls(
            id=str(record.get("id", "")),
            retailer_id=retailer_id,
            name=str(record.get("name", "")),
            package_size_text=record.get("packageSizeText"),
            price_eur=price,
            price_status=str(record.get("priceStatus", "missing")),
            observation_date=observed_at,
            source=str(record.get("source", "unknown")),
            retailer_product_id=record.get("retailerProductId"),
            brand=record.get("brand"),
            attributes=attributes,
            promotion=promotion,
            product_url=record.get("productUrl"),
            source_retrieved_at=record.get("sourceRetrievedAt"),
        )


@dataclass(frozen=True)
class FeedStatus:
    status: str
    source: str | None
    checked_at: str | None
    comparison_eligible: bool
    message: str | None = None


@dataclass(frozen=True)
class RetailerSnapshot:
    id: str
    name: str
    feed_status: FeedStatus
    offers: tuple[RetailerOffer, ...]


@dataclass(frozen=True)
class PriceSnapshot:
    schema_version: int
    generated_at: datetime
    source_id: str
    retailers: Mapping[str, RetailerSnapshot]


@dataclass(frozen=True)
class ShoppingListItem:
    product_id: str
    quantity: Decimal
    preference: Preference = Preference.CHEAPEST
    brand: str | None = None

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError("Shopping quantity must be greater than zero")
        if not isinstance(self.preference, Preference):
            try:
                object.__setattr__(self, "preference", Preference(self.preference))
            except ValueError as error:
                raise ValueError(f"Unsupported shopping preference: {self.preference}") from error
        if self.preference is Preference.BRAND and not (self.brand or "").strip():
            raise ValueError("A brand preference requires a brand name")


@dataclass(frozen=True)
class MatchOverride:
    canonical_product_id: str
    retailer_id: str
    retailer_product_id: str


def load_canonical_products(path: Path | None = None) -> dict[str, CanonicalProduct]:
    catalog_path = path or Path(__file__).resolve().parents[2] / "data" / "catalog.json"
    raw_catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(raw_catalog, list) or len(raw_catalog) != 20:
        raise ValueError("Canonical catalog must contain exactly 20 products")

    products: dict[str, CanonicalProduct] = {}
    for raw in raw_catalog:
        if not isinstance(raw, dict):
            raise ValueError("Catalog entries must be objects")
        product_id = raw.get("id")
        aliases = raw.get("aliases")
        if not isinstance(product_id, str) or not product_id:
            raise ValueError("Catalog product IDs must be non-empty strings")
        if product_id in products:
            raise ValueError(f"Duplicate canonical product ID: {product_id}")
        if not isinstance(aliases, list) or not aliases or any(not isinstance(alias, str) for alias in aliases):
            raise ValueError(f"Product {product_id} needs string match aliases")
        attributes = raw.get("attributes", {})
        strict_attributes = raw.get("strictAttributes", [])
        if (
            not isinstance(attributes, dict)
            or any(not isinstance(key, str) or not isinstance(value, str) for key, value in attributes.items())
            or not isinstance(strict_attributes, list)
            or any(not isinstance(key, str) for key in strict_attributes)
            or not set(strict_attributes).issubset(attributes)
        ):
            raise ValueError(f"Invalid comparison attributes for {product_id}")
        try:
            base_unit = BaseUnit(raw.get("baseUnit"))
        except (TypeError, ValueError) as error:
            raise ValueError(f"Invalid base unit for {product_id}") from error
        products[product_id] = CanonicalProduct(
            id=product_id,
            name=str(raw.get("name", product_id)),
            category=str(raw.get("category", "Overig")),
            base_unit=base_unit,
            aliases=tuple(aliases),
            attributes=attributes,
            strict_attributes=frozenset(strict_attributes),
        )
    return products


def promotion_from_snapshot_record(raw: object) -> Promotion | None:
    if not isinstance(raw, dict):
        return None
    try:
        raw_price = raw["pricePerPackageEUR"]
        return Promotion(
            price_per_package=Decimal(str(raw_price)),
            valid_from=date.fromisoformat(str(raw["validFrom"])[:10]),
            valid_until=date.fromisoformat(str(raw["validUntil"])[:10]),
            terms=str(raw["terms"]),
            minimum_packages=int(raw.get("minimumPackages", 1)),
            member_required=bool(raw.get("memberRequired", False)),
        )
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None


def price_snapshot_from_dict(raw: Mapping[str, Any]) -> PriceSnapshot:
    generated_at = datetime.fromisoformat(str(raw["generatedAt"]).replace("Z", "+00:00"))
    source_id = str(raw.get("source", {}).get("id", "unknown"))
    retailer_snapshots: dict[str, RetailerSnapshot] = {}
    for retailer_id, retailer in raw.get("retailers", {}).items():
        feed = retailer.get("feed", {})
        status = FeedStatus(
            status=str(feed.get("status", "unknown")),
            source=feed.get("source"),
            checked_at=feed.get("checkedAt"),
            comparison_eligible=bool(feed.get("comparisonEligible", False)),
            message=feed.get("message"),
        )
        offers = tuple(
            RetailerOffer.from_snapshot_record(retailer_id, record)
            for record in retailer.get("offers", [])
        )
        retailer_snapshots[retailer_id] = RetailerSnapshot(
            id=retailer_id,
            name=str(retailer.get("name", retailer_id)),
            feed_status=status,
            offers=offers,
        )
    return PriceSnapshot(
        schema_version=int(raw.get("schemaVersion", 0)),
        generated_at=generated_at,
        source_id=source_id,
        retailers=retailer_snapshots,
    )