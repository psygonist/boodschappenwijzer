"""Whole-package costing and fair full/partial basket comparisons."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_CEILING
from typing import Mapping, Sequence

from boodschappenwijzer.domain.matching import find_equivalent_offers, preference_matches
from boodschappenwijzer.domain.models import (
    CanonicalProduct,
    MatchOverride,
    Promotion,
    RetailerOffer,
    ShoppingListItem,
)
from boodschappenwijzer.domain.units import (
    UnitConversionError,
    parse_quantity_text,
    price_per_base_unit,
    require_base_unit,
)


@dataclass(frozen=True)
class CostBreakdown:
    package_count: int
    package_size_in_base_units: Decimal
    regular_total_eur: Decimal
    total_eur: Decimal
    unit_price_eur: Decimal
    promotion_applied: bool
    promotion: Promotion | None


@dataclass(frozen=True)
class ComparedItem:
    product_id: str
    offer: RetailerOffer | None
    cost: CostBreakdown | None
    missing_reason: str | None


@dataclass(frozen=True)
class RetailerBasket:
    retailer_id: str
    items: tuple[ComparedItem, ...]
    missing_product_ids: tuple[str, ...]
    total_eur: Decimal | None
    shared_subtotal_eur: Decimal

    @property
    def complete(self) -> bool:
        return not self.missing_product_ids


@dataclass(frozen=True)
class BasketComparison:
    retailers: Mapping[str, RetailerBasket]
    shared_product_ids: tuple[str, ...]
    winner: str | None


def package_count(requested_quantity: Decimal, package_size: Decimal) -> int:
    if requested_quantity <= 0 or package_size <= 0:
        raise ValueError("Requested and package quantities must be positive")
    return int((requested_quantity / package_size).to_integral_value(rounding=ROUND_CEILING))


def promotion_is_applicable(
    promotion: Promotion,
    *,
    today: date,
    package_quantity: int,
    has_membership: bool = False,
) -> bool:
    return (
        promotion.valid_from <= today <= promotion.valid_until
        and package_quantity >= promotion.minimum_packages
        and (not promotion.member_required or has_membership)
    )


def calculate_offer_cost(
    product: CanonicalProduct,
    offer: RetailerOffer,
    requested_quantity: Decimal,
    *,
    today: date,
    has_membership: bool = False,
) -> CostBreakdown | None:
    has_comparable_date = (
        (offer.price_status == "observed" and offer.observation_date is not None)
        or (offer.price_status == "undated" and offer.observation_date is None)
    )
    if not has_comparable_date or offer.price_eur is None:
        return None
    if offer.price_eur < 0:
        return None
    try:
        package_quantity = parse_quantity_text(offer.package_size_text)
        package_amount = require_base_unit(package_quantity, product.base_unit)
    except UnitConversionError:
        return None

    packages = package_count(requested_quantity, package_amount)
    regular_total = offer.price_eur * packages
    promotion = offer.promotion
    promotion_applied = bool(
        promotion
        and promotion_is_applicable(
            promotion,
            today=today,
            package_quantity=packages,
            has_membership=has_membership,
        )
    )
    total = promotion.price_per_package * packages if promotion_applied and promotion else regular_total
    return CostBreakdown(
        package_count=packages,
        package_size_in_base_units=package_amount,
        regular_total_eur=regular_total,
        total_eur=total,
        unit_price_eur=price_per_base_unit(total / packages, package_quantity),
        promotion_applied=promotion_applied,
        promotion=promotion if promotion_applied else None,
    )


def _select_item_offer(
    item: ShoppingListItem,
    product: CanonicalProduct,
    retailer_id: str,
    offers: Sequence[RetailerOffer],
    *,
    today: date,
    has_membership: bool,
    override: MatchOverride | None,
) -> ComparedItem:
    equivalent = find_equivalent_offers(product, offers)
    if override:
        if override.canonical_product_id != product.id or override.retailer_id != retailer_id:
            return ComparedItem(item.product_id, None, None, "invalid-override-key")
        equivalent = [
            offer
            for offer in equivalent
            if offer.id == override.retailer_product_id
            or offer.retailer_product_id == override.retailer_product_id
        ]
        if not equivalent:
            return ComparedItem(item.product_id, None, None, "override-not-equivalent-or-unavailable")
    else:
        equivalent = [offer for offer in equivalent if preference_matches(item, offer)]

    priced: list[tuple[CostBreakdown, RetailerOffer]] = []
    for offer in equivalent:
        cost = calculate_offer_cost(
            product,
            offer,
            item.quantity,
            today=today,
            has_membership=has_membership,
        )
        if cost is not None:
            priced.append((cost, offer))

    if not priced:
        reason = "brand-unavailable" if item.brand else "no-valid-equivalent-price"
        return ComparedItem(item.product_id, None, None, reason)

    cost, offer = min(priced, key=lambda pair: (pair[0].total_eur, pair[0].unit_price_eur, pair[1].id))
    return ComparedItem(item.product_id, offer, cost, None)


def compare_basket(
    items: Sequence[ShoppingListItem],
    products: Mapping[str, CanonicalProduct],
    retailer_offers: Mapping[str, Sequence[RetailerOffer]],
    *,
    today: date | None = None,
    has_membership: bool = False,
    match_overrides: Mapping[tuple[str, str], MatchOverride] | None = None,
) -> BasketComparison:
    comparison_date = today or date.today()
    overrides = match_overrides or {}
    for item in items:
        if item.product_id not in products:
            raise ValueError(f"Unknown canonical product: {item.product_id}")
    if not items or not retailer_offers:
        return BasketComparison({}, (), None)

    item_results: dict[str, list[ComparedItem]] = {}
    missing_by_retailer: dict[str, tuple[str, ...]] = {}
    totals: dict[str, Decimal | None] = {}

    for retailer_id, offers in retailer_offers.items():
        results: list[ComparedItem] = []
        for item in items:
            product = products[item.product_id]
            override = overrides.get((item.product_id, retailer_id))
            results.append(
                _select_item_offer(
                    item,
                    product,
                    retailer_id,
                    offers,
                    today=comparison_date,
                    has_membership=has_membership,
                    override=override,
                )
            )
        item_results[retailer_id] = results
        missing = tuple(result.product_id for result in results if result.cost is None)
        missing_by_retailer[retailer_id] = missing
        totals[retailer_id] = (
            sum((result.cost.total_eur for result in results if result.cost), Decimal("0"))
            if not missing
            else None
        )

    if not retailer_offers:
        return BasketComparison({}, (), None)

    available_everywhere = set.intersection(
        *(
            {result.product_id for result in item_results[retailer_id] if result.cost is not None}
            for retailer_id in retailer_offers
        )
    )
    shared_ids = tuple(item.product_id for item in items if item.product_id in available_everywhere)
    baskets: dict[str, RetailerBasket] = {}
    for retailer_id, results in item_results.items():
        shared_subtotal = sum(
            (
                result.cost.total_eur
                for result in results
                if result.product_id in available_everywhere and result.cost is not None
            ),
            Decimal("0"),
        )
        baskets[retailer_id] = RetailerBasket(
            retailer_id=retailer_id,
            items=tuple(results),
            missing_product_ids=missing_by_retailer[retailer_id],
            total_eur=totals[retailer_id],
            shared_subtotal_eur=shared_subtotal,
        )

    complete_totals = [(total, retailer_id) for retailer_id, total in totals.items() if total is not None]
    winner = min(complete_totals)[1] if complete_totals else None
    return BasketComparison(baskets, shared_ids, winner)