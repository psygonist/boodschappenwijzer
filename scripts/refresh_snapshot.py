#!/usr/bin/env python3
"""Refresh the static snapshot from Checkjebon's public data file."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from boodschappenwijzer.ingestion.http import FetchError, fetch_json
from boodschappenwijzer.ingestion.snapshot import (
    SOURCE_RAW_URL,
    build_snapshot,
    utc_now,
    write_snapshot,
)

LOGGER = logging.getLogger("snapshot-refresh")
SNAPSHOT_PATH = ROOT / "data" / "snapshot.json"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    previous = None
    if SNAPSHOT_PATH.exists():
        try:
            previous = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            LOGGER.error("Existing snapshot is unreadable; refusing to replace it: %s", error)
            return 1

    try:
        source_data = fetch_json(SOURCE_RAW_URL)
        retrieved_at = utc_now()
        snapshot = build_snapshot(
            source_data,
            previous_snapshot=previous,
            generated_at=utc_now(),
            source_retrieved_at=retrieved_at,
        )
        write_snapshot(snapshot, SNAPSHOT_PATH)
    except (FetchError, OSError, ValueError) as error:
        LOGGER.error("Snapshot refresh failed; the last published file was retained: %s", error)
        return 1

    counts = {
        code: len(retailer["offers"])
        for code, retailer in snapshot["retailers"].items()
    }
    LOGGER.info("Published snapshot; all imported prices remain undated: %s", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())