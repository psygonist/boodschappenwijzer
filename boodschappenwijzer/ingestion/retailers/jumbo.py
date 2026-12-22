"""Jumbo mapper for Checkjebon records; this module does not scrape Jumbo."""

from boodschappenwijzer.ingestion.retailers.common import normalize_retailer_records


def normalize(raw_retailer: object, *, source_retrieved_at: str) -> list[dict[str, object]]:
    return normalize_retailer_records("jumbo", raw_retailer, source_retrieved_at=source_retrieved_at)