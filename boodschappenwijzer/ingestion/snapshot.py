"""Build and validate versioned snapshots from permitted source data."""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from boodschappenwijzer.domain.matching import is_equivalent
from boodschappenwijzer.domain.models import RetailerOffer, load_canonical_products
from boodschappenwijzer.ingestion.retailers import ah, jumbo

LOGGER = logging.getLogger(__name__)
RETAILERS = {
    "ah": {"name": "Albert Heijn", "normalizer": ah.normalize},
    "jumbo": {"name": "Jumbo", "normalizer": jumbo.normalize},
}
CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "catalog.json"
SOURCE_URL = "https://github.com/supermarkt/checkjebon/blob/main/data/supermarkets.json"
SOURCE_RAW_URL = "https://raw.githubusercontent.com/supermarkt/checkjebon/main/data/supermarkets.json"
ATTRIBUTION = "Bron: Checkjebon — https://checkjebon.nl/"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_catalog(path: Path = CATALOG_PATH) -> list[dict[str, Any]]:
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(catalog, list) or len(catalog) != 20:
        raise ValueError("The starter catalog must contain exactly 20 products")
    ids = [product.get("id") for product in catalog if isinstance(product, dict)]
    if len(ids) != 20 or len(set(ids)) != 20 or any(not item for item in ids):
        raise ValueError("Catalog product IDs must be present and unique")
    return catalog


def _source_retailers(source_data: object) -> dict[str, object]:
    if not isinstance(source_data, list):
        raise ValueError("Checkjebon source must be a list of retailer feeds")
    by_code: dict[str, object] = {}
    for item in source_data:
        if isinstance(item, dict) and isinstance(item.get("n"), str):
            by_code[item["n"]] = item
    return by_code


def _failed_retailer(
    code: str,
    name: str,
    error: Exception,
    previous: dict[str, Any] | None,
    generated_at: str,
    canonical_products: list[Any],
) -> dict[str, Any]:
    LOGGER.error("Could not normalize %s Checkjebon feed: %s", code, error)
    if previous and isinstance(previous.get("offers"), list):
        retained = copy.deepcopy(previous)
        retained["offers"] = _matching_offers(
            code, retained["offers"], canonical_products
        )
        old_feed = retained.get("feed", {})
        retained["feed"] = {
            **(old_feed if isinstance(old_feed, dict) else {}),
            "status": "stale",
            "checkedAt": generated_at,
            "comparisonEligible": False,
            "message": "De bronverwerking is mislukt; de laatst beschikbare gegevens zijn bewaard.",
        }
        return retained
    return {
        "id": code,
        "name": name,
        "feed": {
            "status": "error",
            "checkedAt": generated_at,
            "comparisonEligible": False,
            "message": "De Checkjebon-feed kon niet worden verwerkt.",
        },
        "offers": [],
    }


def _matching_offers(
    code: str, offers: list[object], canonical_products: list[Any]
) -> list[dict[str, Any]]:
    matching: list[dict[str, Any]] = []
    for offer in offers:
        if not isinstance(offer, dict):
            continue
        parsed_offer = RetailerOffer.from_snapshot_record(code, offer)
        if any(is_equivalent(product, parsed_offer) for product in canonical_products):
            matching.append(offer)
    return matching


def build_snapshot(
    source_data: object,
    *,
    previous_snapshot: dict[str, Any] | None = None,
    generated_at: str | None = None,
    source_retrieved_at: str | None = None,
) -> dict[str, Any]:
    generated_at = generated_at or utc_now()
    source_retrieved_at = source_retrieved_at or generated_at
    raw_retailers = _source_retailers(source_data)
    canonical_products = list(load_canonical_products().values())
    previous_retailers = (previous_snapshot or {}).get("retailers", {})
    if not isinstance(previous_retailers, dict):
        previous_retailers = {}

    retailers: dict[str, dict[str, Any]] = {}
    for code, config in RETAILERS.items():
        try:
            offers = config["normalizer"](
                raw_retailers.get(code), source_retrieved_at=source_retrieved_at
            )
            offers = _matching_offers(code, offers, canonical_products)
            retailers[code] = {
                "id": code,
                "name": config["name"],
                "feed": {
                    "status": "undated" if offers else "empty",
                    "source": "checkjebon",
                    "checkedAt": source_retrieved_at,
                    "comparisonEligible": any(offer["priceEUR"] is not None for offer in offers),
                    "message": (
                        "Checkjebon levert geen individuele prijswaarnemingsdatum; "
                        "beschikbare prijzen worden wel voor vergelijking gebruikt."
                        if any(offer["priceEUR"] is not None for offer in offers)
                        else "Er zijn geen prijzen voor producten uit de basislijst beschikbaar in deze feed."
                    ),
                    "offerCount": len(offers),
                },
                "offers": offers,
            }
        except Exception as error:
            previous = previous_retailers.get(code)
            retailers[code] = _failed_retailer(
                code,
                config["name"],
                error,
                previous if isinstance(previous, dict) else None,
                generated_at,
                canonical_products,
            )

    snapshot = {
        "schemaVersion": 1,
        "generatedAt": generated_at,
        "source": {
            "id": "checkjebon",
            "name": "Checkjebon",
            "url": SOURCE_URL,
            "rawUrl": SOURCE_RAW_URL,
            "attribution": ATTRIBUTION,
            "retrievedAt": source_retrieved_at,
            "dataLicenseNote": (
                "Checkjebon beschrijft de prijsdata als herbruikbaar; "
                "een afzonderlijke datalicentie is niet vermeld."
            ),
        },
        "catalog": load_catalog(),
        "retailers": retailers,
    }
    validate_snapshot(snapshot)
    return snapshot


def validate_snapshot(snapshot: object) -> None:
    if not isinstance(snapshot, dict) or snapshot.get("schemaVersion") != 1:
        raise ValueError("Unsupported snapshot schema")
    if not isinstance(snapshot.get("generatedAt"), str):
        raise ValueError("Snapshot must include its generation timestamp")
    if not isinstance(snapshot.get("source"), dict):
        raise ValueError("Snapshot must include source attribution")
    catalog = snapshot.get("catalog")
    if not isinstance(catalog, list) or len(catalog) != 20:
        raise ValueError("Snapshot must include the 20-product starter catalog")

    retailers = snapshot.get("retailers")
    if not isinstance(retailers, dict) or set(retailers) != set(RETAILERS):
        raise ValueError("Snapshot must contain isolated AH and Jumbo feeds")
    for code, retailer in retailers.items():
        if not isinstance(retailer, dict) or not isinstance(retailer.get("offers"), list):
            raise ValueError(f"Invalid offer list for {code}")
        for offer in retailer["offers"]:
            if not isinstance(offer, dict):
                raise ValueError(f"Invalid offer in {code}")
            price_date = offer.get("priceObservationDate")
            price_status = offer.get("priceStatus")
            if price_status == "undated" and price_date is not None:
                raise ValueError("Undated offers cannot carry an observation date")
            if offer.get("priceEUR") is not None and price_date is None and price_status != "undated":
                raise ValueError("Prices without observation dates must remain undated")


def write_snapshot(snapshot: dict[str, Any], path: Path) -> None:
    validate_snapshot(snapshot)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as temporary_file:
            temporary_path = temporary_file.name
            json.dump(snapshot, temporary_file, ensure_ascii=False, separators=(",", ":"))
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)