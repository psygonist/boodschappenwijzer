"""Shared normalization for products in the Checkjebon dataset."""

from __future__ import annotations

import hashlib
from urllib.parse import urljoin, urlsplit


CHECKJEBON_SOURCE_URL = "https://github.com/supermarkt/checkjebon/blob/main/data/supermarkets.json"


def normalize_retailer_records(
    retailer_code: str,
    raw_retailer: object,
    *,
    source_retrieved_at: str,
) -> list[dict[str, object]]:
    if not isinstance(raw_retailer, dict) or raw_retailer.get("n") != retailer_code:
        raise ValueError(f"Missing or invalid Checkjebon feed for {retailer_code}")

    products = raw_retailer.get("d")
    if not isinstance(products, list):
        raise ValueError(f"Invalid product list for {retailer_code}")

    base_url = raw_retailer.get("u")
    if not isinstance(base_url, str):
        base_url = ""
    normalized: list[dict[str, object]] = []

    for index, product in enumerate(products):
        if not isinstance(product, dict):
            continue
        name = product.get("n")
        if not isinstance(name, str) or not name.strip():
            continue

        raw_link = product.get("l")
        product_link = raw_link.strip() if isinstance(raw_link, str) else ""
        product_id = product_link.split("/", 1)[0] if product_link else ""
        package_size = product.get("s")
        if not isinstance(package_size, str) or not package_size.strip():
            package_size = None
        if not product_id:
            identity = f"{retailer_code}\0{name.strip()}\0{package_size or ''}\0{index}"
            product_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]

        price = product.get("p")
        if isinstance(price, bool) or not isinstance(price, (int, float)) or price < 0:
            price = None
        else:
            price = round(float(price), 2)

        product_url = urljoin(base_url, product_link) if product_link and base_url else None
        if product_url and urlsplit(product_url).scheme != "https":
            product_url = None

        normalized.append(
            {
                "id": f"{retailer_code}:{product_id}",
                "retailerProductId": product_id,
                "name": name.strip(),
                "packageSizeText": package_size,
                "priceEUR": price,
                "priceStatus": "undated" if price is not None else "missing",
                "priceObservationDate": None,
                "productUrl": product_url,
                "source": "checkjebon",
                "sourceRetrievedAt": source_retrieved_at,
            }
        )

    return normalized