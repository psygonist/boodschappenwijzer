"""Conservative product equivalence and match selection."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from boodschappenwijzer.domain.models import CanonicalProduct, RetailerOffer, ShoppingListItem


def normalize_text(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    unaccented = "".join(character for character in folded if not unicodedata.combining(character))
    return re.sub(r"[^a-z0-9]+", " ", unaccented).strip()


def _contains_phrase(text: str, phrase: str) -> bool:
    normalized_text = f" {normalize_text(text)} "
    normalized_phrase = f" {normalize_text(phrase)} "
    return normalized_phrase.strip() in normalized_text


def extract_attributes(name: str) -> dict[str, str]:
    normalized = normalize_text(name)
    attributes: dict[str, str] = {}
    if re.search(r"\bhalf\s*vol(?:le)?\b", normalized):
        attributes["milkFat"] = "semi-skimmed"
    elif re.search(r"\bvol(?:le)?\b", normalized):
        attributes["milkFat"] = "whole"
    elif re.search(r"\bmager(?:e)?\b", normalized):
        attributes["milkFat"] = "skimmed"

    if re.search(r"\b(diepvries|bevroren|frozen)\b", normalized):
        attributes["storage"] = "frozen"
    elif re.search(r"\b(vers|verse|koelvers|fresh)\b", normalized):
        attributes["storage"] = "fresh"

    if re.search(r"\bscharrel\b", normalized):
        attributes["eggHousing"] = "scharrel"
    if re.search(r"\b(rode|red)\b", normalized):
        attributes["onionColor"] = "red"
    elif re.search(r"\b(gele|yellow)\b", normalized):
        attributes["onionColor"] = "yellow"
    return attributes


def is_equivalent(product: CanonicalProduct, offer: RetailerOffer) -> bool:
    if not offer.name or not any(_contains_phrase(offer.name, alias) for alias in product.aliases):
        return False

    inferred = extract_attributes(offer.name)
    inferred.update(offer.attributes)
    for key, expected_value in product.attributes.items():
        actual_value = inferred.get(key)
        if actual_value is not None and actual_value != expected_value:
            return False
        if key in product.strict_attributes and actual_value is None:
            return False
    return True


def find_equivalent_offers(
    product: CanonicalProduct, offers: Iterable[RetailerOffer]
) -> list[RetailerOffer]:
    return [offer for offer in offers if is_equivalent(product, offer)]


def brand_matches(offer: RetailerOffer, brand: str) -> bool:
    if offer.brand and normalize_text(offer.brand) == normalize_text(brand):
        return True
    return _contains_phrase(offer.name, brand)


def preference_matches(item: ShoppingListItem, offer: RetailerOffer) -> bool:
    if item.brand is None:
        return True
    return brand_matches(offer, item.brand)