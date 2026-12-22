from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal

from boodschappenwijzer.domain.comparison import (
    calculate_offer_cost,
    compare_basket,
    package_count,
    promotion_is_applicable,
)
from boodschappenwijzer.domain.matching import find_equivalent_offers, is_equivalent
from boodschappenwijzer.domain.models import (
    BaseUnit,
    MatchOverride,
    Preference,
    Promotion,
    RetailerOffer,
    ShoppingListItem,
    load_canonical_products,
)
from boodschappenwijzer.domain.units import (
    UnitConversionError,
    parse_quantity_text,
    price_per_base_unit,
    quantity_to_base,
    require_base_unit,
)

TODAY = date(2026, 12, 22)
OBSERVED = date(2026, 12, 21)
PRODUCTS = load_canonical_products()


def offer(
    offer_id: str,
    retailer_id: str,
    name: str,
    package_size: str,
    price: str,
    *,
    brand: str | None = None,
    price_status: str = "observed",
    observation_date: date | None = OBSERVED,
    promotion: Promotion | None = None,
) -> RetailerOffer:
    return RetailerOffer(
        id=offer_id,
        retailer_id=retailer_id,
        retailer_product_id=offer_id,
        name=name,
        package_size_text=package_size,
        price_eur=Decimal(price),
        price_status=price_status,
        observation_date=observation_date,
        source="fixture",
        brand=brand,
        promotion=promotion,
    )


class UnitConversionTests(unittest.TestCase):
    def test_mass_and_volume_convert_to_base_units(self) -> None:
        self.assertEqual(quantity_to_base("500", "g").amount, Decimal("0.500"))
        self.assertEqual(quantity_to_base("1,5", "kg").amount, Decimal("1.5"))
        self.assertEqual(quantity_to_base("250", "ml").amount, Decimal("0.250"))
        self.assertEqual(parse_quantity_text("75 cl").amount, Decimal("0.75"))
        self.assertEqual(parse_quantity_text("1.5 L").base_unit, BaseUnit.LITER)

    def test_pieces_per_item_and_multipacks_are_supported(self) -> None:
        pieces = parse_quantity_text("per stuk")
        multipack = parse_quantity_text("2 x 250 ml")
        count = parse_quantity_text("6 stuks")
        self.assertEqual((pieces.amount, pieces.base_unit), (Decimal("1"), BaseUnit.PIECE))
        self.assertEqual((multipack.amount, multipack.base_unit), (Decimal("0.500"), BaseUnit.LITER))
        self.assertEqual((count.amount, count.base_unit), (Decimal("6"), BaseUnit.PIECE))

    def test_invalid_missing_and_incompatible_units_are_rejected(self) -> None:
        for value in (None, "", "unknown", "0 g", "-2 ml"):
            with self.subTest(value=value), self.assertRaises(UnitConversionError):
                parse_quantity_text(value)
        with self.assertRaises(UnitConversionError):
            require_base_unit(parse_quantity_text("500 g"), BaseUnit.LITER)

    def test_unit_price_uses_the_normalized_base_quantity(self) -> None:
        quantity = parse_quantity_text("250 ml")
        self.assertEqual(price_per_base_unit("2.50", quantity), Decimal("10"))


class ProductMatchingTests(unittest.TestCase):
    def test_matching_requires_the_same_milk_fat_variant(self) -> None:
        product = PRODUCTS["milk-semi-skimmed"]
        semi_skimmed = offer("milk-semi", "ah", "AH Halfvolle melk", "1 l", "1.50")
        full_fat = offer("milk-full", "ah", "AH Volle melk", "1 l", "1.40")
        unspecified = offer("milk-unspecified", "ah", "AH Melk", "1 l", "1.20")
        self.assertTrue(is_equivalent(product, semi_skimmed))
        self.assertFalse(is_equivalent(product, full_fat))
        self.assertFalse(is_equivalent(product, unspecified))

    def test_fresh_product_excludes_frozen_variant(self) -> None:
        product = PRODUCTS["chicken-fillet"]
        fresh = offer("chicken-fresh", "jumbo", "Jumbo Verse kipfilet", "500 g", "5.00")
        frozen = offer("chicken-frozen", "jumbo", "Jumbo Diepvries kipfilet", "500 g", "4.00")
        self.assertTrue(is_equivalent(product, fresh))
        self.assertFalse(is_equivalent(product, frozen))

    def test_alias_matching_is_accent_and_case_insensitive(self) -> None:
        product = PRODUCTS["olive-oil"]
        olive_oil = offer("oil-1", "ah", "AH OLÍJFOLIE extra vergine", "750 ml", "8.00")
        self.assertEqual(find_equivalent_offers(product, [olive_oil]), [olive_oil])


class BasketComparisonTests(unittest.TestCase):
    def test_twenty_product_fixture_ranks_complete_basket_and_compares_shared_items(self) -> None:
        items = [ShoppingListItem(product.id, Decimal("1")) for product in PRODUCTS.values()]
        package_sizes = {"kg": "1 kg", "l": "1 l", "stuk": "1 stuk"}
        ah_offers = [
            offer(
                f"ah-{product.id}",
                "ah",
                f"AH {product.name}",
                package_sizes[product.base_unit.value],
                "2.00",
            )
            for product in PRODUCTS.values()
        ]
        jumbo_offers = [
            offer(
                f"jumbo-{product.id}",
                "jumbo",
                f"Jumbo {product.name}",
                package_sizes[product.base_unit.value],
                "1.50",
            )
            for product in list(PRODUCTS.values())[1:]
        ]

        comparison = compare_basket(
            items,
            PRODUCTS,
            {"ah": ah_offers, "jumbo": jumbo_offers},
            today=TODAY,
        )

        self.assertEqual(len(items), 20)
        self.assertEqual(comparison.winner, "ah")
        self.assertEqual(comparison.retailers["ah"].total_eur, Decimal("40.00"))
        self.assertIsNone(comparison.retailers["jumbo"].total_eur)
        self.assertEqual(comparison.retailers["jumbo"].missing_product_ids, (items[0].product_id,))
        self.assertEqual(len(comparison.shared_product_ids), 19)
        self.assertEqual(comparison.retailers["ah"].shared_subtotal_eur, Decimal("38.00"))
        self.assertEqual(comparison.retailers["jumbo"].shared_subtotal_eur, Decimal("28.50"))

    def test_whole_pack_rounding_and_total_cost(self) -> None:
        product = PRODUCTS["wholegrain-pasta"]
        pasta = offer("pasta-1", "ah", "AH Volkoren pasta", "500 g", "2.00")
        cost = calculate_offer_cost(
            product, pasta, Decimal("1.1"), today=TODAY
        )
        self.assertIsNotNone(cost)
        self.assertEqual(package_count(Decimal("1.1"), Decimal("0.5")), 3)
        self.assertEqual(cost.package_count, 3)
        self.assertEqual(cost.total_eur, Decimal("6.00"))
        self.assertEqual(cost.unit_price_eur, Decimal("4.00"))

    def test_promotion_requires_dates_quantity_and_membership(self) -> None:
        promotion = Promotion(
            price_per_package=Decimal("1.50"),
            valid_from=date(2026, 12, 20),
            valid_until=date(2026, 12, 31),
            terms="Alleen met Jumbo Extra's; minimaal twee verpakkingen.",
            minimum_packages=2,
            member_required=True,
        )
        self.assertTrue(
            promotion_is_applicable(
                promotion, today=TODAY, package_quantity=2, has_membership=True
            )
        )
        self.assertFalse(
            promotion_is_applicable(
                promotion, today=TODAY, package_quantity=1, has_membership=True
            )
        )
        self.assertFalse(
            promotion_is_applicable(
                promotion, today=TODAY, package_quantity=2, has_membership=False
            )
        )
        self.assertFalse(
            promotion_is_applicable(
                promotion, today=date(2027, 1, 1), package_quantity=2, has_membership=True
            )
        )

        product = PRODUCTS["wholegrain-pasta"]
        pasta = offer(
            "pasta-promo", "jumbo", "Jumbo Volkorenpasta", "500 g", "2.00", promotion=promotion
        )
        cost_without_membership = calculate_offer_cost(
            product, pasta, Decimal("1"), today=TODAY, has_membership=False
        )
        cost_with_membership = calculate_offer_cost(
            product, pasta, Decimal("1"), today=TODAY, has_membership=True
        )
        self.assertEqual(cost_without_membership.total_eur, Decimal("4.00"))
        self.assertEqual(cost_with_membership.total_eur, Decimal("3.00"))
        self.assertTrue(cost_with_membership.promotion_applied)

    def test_incomplete_retailer_cannot_win_and_shared_total_is_separate(self) -> None:
        items = [
            ShoppingListItem("milk-semi-skimmed", Decimal("1")),
            ShoppingListItem("wholegrain-bread", Decimal("0.5")),
        ]
        ah_offers = [
            offer("ah-milk", "ah", "AH Halfvolle melk", "1 l", "1.00"),
            offer("ah-bread", "ah", "AH Volkorenbrood", "500 g", "3.00"),
        ]
        jumbo_offers = [offer("jumbo-milk", "jumbo", "Jumbo Halfvolle melk", "1 l", "1.50")]

        comparison = compare_basket(
            items,
            PRODUCTS,
            {"ah": ah_offers, "jumbo": jumbo_offers},
            today=TODAY,
        )

        self.assertEqual(comparison.winner, "ah")
        self.assertEqual(comparison.retailers["ah"].total_eur, Decimal("4.00"))
        self.assertIsNone(comparison.retailers["jumbo"].total_eur)
        self.assertEqual(comparison.retailers["jumbo"].missing_product_ids, ("wholegrain-bread",))
        self.assertEqual(comparison.shared_product_ids, ("milk-semi-skimmed",))
        self.assertEqual(comparison.retailers["ah"].shared_subtotal_eur, Decimal("1.00"))
        self.assertEqual(comparison.retailers["jumbo"].shared_subtotal_eur, Decimal("1.50"))

    def test_no_complete_basket_has_no_winner(self) -> None:
        items = [
            ShoppingListItem("milk-semi-skimmed", Decimal("1")),
            ShoppingListItem("wholegrain-bread", Decimal("0.5")),
        ]
        comparison = compare_basket(
            items,
            PRODUCTS,
            {
                "ah": [offer("ah-milk", "ah", "AH Halfvolle melk", "1 l", "1.00")],
                "jumbo": [offer("jumbo-bread", "jumbo", "Jumbo Volkorenbrood", "500 g", "2.00")],
            },
            today=TODAY,
        )
        self.assertIsNone(comparison.winner)
        self.assertEqual(comparison.shared_product_ids, ())

    def test_match_override_replaces_cheapest_automatic_match(self) -> None:
        items = [ShoppingListItem("milk-semi-skimmed", Decimal("1"))]
        cheap = offer("ah-milk-cheap", "ah", "AH Halfvolle melk", "1 l", "1.00")
        selected = offer("ah-milk-selected", "ah", "Campina Halfvolle melk", "1 l", "1.80")
        override = MatchOverride(
            canonical_product_id="milk-semi-skimmed",
            retailer_id="ah",
            retailer_product_id="ah-milk-selected",
        )
        comparison = compare_basket(
            items,
            PRODUCTS,
            {"ah": [cheap, selected]},
            today=TODAY,
            match_overrides={("milk-semi-skimmed", "ah"): override},
        )
        self.assertEqual(
            comparison.retailers["ah"].items[0].offer.id,
            "ah-milk-selected",
        )
        self.assertEqual(comparison.retailers["ah"].total_eur, Decimal("1.80"))

    def test_undated_checkjebon_prices_are_comparable(self) -> None:
        undated = offer(
            "undated-milk",
            "ah",
            "AH Halfvolle melk",
            "1 l",
            "1.00",
            price_status="undated",
            observation_date=None,
        )
        comparison = compare_basket(
            [ShoppingListItem("milk-semi-skimmed", Decimal("1"))],
            PRODUCTS,
            {"ah": [undated]},
            today=TODAY,
        )
        self.assertEqual(comparison.winner, "ah")
        self.assertEqual(comparison.retailers["ah"].total_eur, Decimal("1.00"))
        self.assertEqual(comparison.retailers["ah"].missing_product_ids, ())

    def test_missing_undated_price_is_not_comparable(self) -> None:
        missing = replace(
            offer(
                "missing-milk",
                "ah",
                "AH Halfvolle melk",
                "1 l",
                "1.00",
                price_status="undated",
                observation_date=None,
            ),
            price_eur=None,
            price_status="missing",
        )
        cost = calculate_offer_cost(
            PRODUCTS["milk-semi-skimmed"], missing, Decimal("1"), today=TODAY
        )
        self.assertIsNone(cost)

    def test_brand_preference_only_uses_the_requested_brand(self) -> None:
        item = ShoppingListItem(
            "milk-semi-skimmed", Decimal("1"), preference=Preference.BRAND, brand="Campina"
        )
        ah_own = offer("ah-milk", "ah", "AH Halfvolle melk", "1 l", "1.00")
        campina = offer("campina-milk", "ah", "Campina Halfvolle melk", "1 l", "1.80")
        comparison = compare_basket([item], PRODUCTS, {"ah": [ah_own, campina]}, today=TODAY)
        self.assertEqual(comparison.retailers["ah"].items[0].offer.id, "campina-milk")
        self.assertEqual(comparison.retailers["ah"].total_eur, Decimal("1.80"))


if __name__ == "__main__":
    unittest.main()