"""Quantity parsing and conversion to kg, litres, and pieces."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from boodschappenwijzer.domain.models import BaseUnit


class UnitConversionError(ValueError):
    """Raised for missing, invalid, or dimensionally incompatible quantities."""


@dataclass(frozen=True)
class ParsedQuantity:
    amount: Decimal
    base_unit: BaseUnit
    raw_text: str


_DECIMAL = r"(?:\d+(?:[.,]\d+)?)"
_MULTIPACK = re.compile(rf"^(\d+)\s*[x×]\s*({_DECIMAL})\s*([a-z]+)$", re.IGNORECASE)
_QUANTITY = re.compile(rf"^({_DECIMAL})\s*([a-z]+)$", re.IGNORECASE)

_UNIT_FACTORS: dict[str, tuple[BaseUnit, Decimal]] = {
    "g": (BaseUnit.KILOGRAM, Decimal("0.001")),
    "gr": (BaseUnit.KILOGRAM, Decimal("0.001")),
    "gram": (BaseUnit.KILOGRAM, Decimal("0.001")),
    "grammen": (BaseUnit.KILOGRAM, Decimal("0.001")),
    "kg": (BaseUnit.KILOGRAM, Decimal("1")),
    "kilogram": (BaseUnit.KILOGRAM, Decimal("1")),
    "kilogrammen": (BaseUnit.KILOGRAM, Decimal("1")),
    "ml": (BaseUnit.LITER, Decimal("0.001")),
    "milliliter": (BaseUnit.LITER, Decimal("0.001")),
    "millilitre": (BaseUnit.LITER, Decimal("0.001")),
    "cl": (BaseUnit.LITER, Decimal("0.01")),
    "l": (BaseUnit.LITER, Decimal("1")),
    "lt": (BaseUnit.LITER, Decimal("1")),
    "liter": (BaseUnit.LITER, Decimal("1")),
    "litre": (BaseUnit.LITER, Decimal("1")),
    "stuk": (BaseUnit.PIECE, Decimal("1")),
    "stuks": (BaseUnit.PIECE, Decimal("1")),
    "st": (BaseUnit.PIECE, Decimal("1")),
    "pc": (BaseUnit.PIECE, Decimal("1")),
    "pcs": (BaseUnit.PIECE, Decimal("1")),
    "piece": (BaseUnit.PIECE, Decimal("1")),
    "pieces": (BaseUnit.PIECE, Decimal("1")),
}


def _decimal(value: str) -> Decimal:
    try:
        amount = Decimal(value.replace(",", "."))
    except InvalidOperation as error:
        raise UnitConversionError(f"Invalid quantity: {value}") from error
    if not amount.is_finite() or amount <= 0:
        raise UnitConversionError("Quantity must be a positive finite number")
    return amount


def quantity_to_base(amount: Decimal | int | float | str, unit: str) -> ParsedQuantity:
    unit_key = unit.strip().casefold()
    try:
        base_unit, factor = _UNIT_FACTORS[unit_key]
    except KeyError as error:
        raise UnitConversionError(f"Unsupported unit: {unit or '(missing)'}") from error
    parsed_amount = _decimal(str(amount))
    return ParsedQuantity(parsed_amount * factor, base_unit, f"{amount} {unit}".strip())


def parse_quantity_text(text: str | None) -> ParsedQuantity:
    if not isinstance(text, str) or not text.strip():
        raise UnitConversionError("Package quantity is missing")
    raw_text = text.strip()
    normalized = " ".join(raw_text.casefold().split())
    if normalized == "per stuk":
        return ParsedQuantity(Decimal("1"), BaseUnit.PIECE, raw_text)

    multipack = _MULTIPACK.fullmatch(normalized)
    if multipack:
        count = int(multipack.group(1))
        each = _decimal(multipack.group(2))
        unit = multipack.group(3)
        quantity = quantity_to_base(each * count, unit)
        return ParsedQuantity(quantity.amount, quantity.base_unit, raw_text)

    match = _QUANTITY.fullmatch(normalized)
    if not match:
        raise UnitConversionError(f"Unrecognized package quantity: {raw_text}")
    return quantity_to_base(match.group(1), match.group(2))


def price_per_base_unit(price_eur: Decimal | int | float | str, quantity: ParsedQuantity) -> Decimal:
    price = Decimal(str(price_eur))
    if not price.is_finite() or price < 0:
        raise ValueError("Price must be a non-negative finite amount")
    if quantity.amount <= 0:
        raise UnitConversionError("Package quantity must be positive")
    return price / quantity.amount


def require_base_unit(quantity: ParsedQuantity, expected: BaseUnit) -> Decimal:
    if quantity.base_unit is not expected:
        raise UnitConversionError(
            f"Cannot compare {quantity.base_unit.value} with {expected.value}"
        )
    return quantity.amount