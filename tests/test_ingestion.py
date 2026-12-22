from __future__ import annotations

import json
import unittest
from pathlib import Path
from urllib.error import HTTPError
from boodschappenwijzer.domain.matching import is_equivalent
from boodschappenwijzer.domain.models import RetailerOffer, load_canonical_products
from boodschappenwijzer.ingestion.http import FetchError, USER_AGENT, fetch_json
from boodschappenwijzer.ingestion.snapshot import build_snapshot, load_catalog, write_snapshot

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "checkjebon-small.json"
TIMESTAMP = "2026-12-22T12:00:00Z"


def load_fixture() -> list[dict[str, object]]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


class MockResponse:
    def __init__(self, body: bytes, *, status: int = 200, headers: dict[str, str] | None = None):
        self.body = body
        self.status = status
        self.headers = headers or {}

    def __enter__(self) -> MockResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body


class SnapshotImportTests(unittest.TestCase):
    def test_catalog_has_twenty_unique_products(self) -> None:
        catalog = load_catalog()
        self.assertEqual(len(catalog), 20)
        self.assertEqual(len({product["id"] for product in catalog}), 20)

    def test_prices_without_observation_dates_are_comparison_eligible(self) -> None:
        snapshot = build_snapshot(
            load_fixture(), generated_at=TIMESTAMP, source_retrieved_at=TIMESTAMP
        )

        ah = snapshot["retailers"]["ah"]
        jumbo = snapshot["retailers"]["jumbo"]
        self.assertEqual(ah["feed"]["status"], "undated")
        self.assertTrue(ah["feed"]["comparisonEligible"])
        self.assertEqual(jumbo["feed"]["status"], "undated")
        self.assertTrue(jumbo["feed"]["comparisonEligible"])
        for retailer in (ah, jumbo):
            for offer in retailer["offers"]:
                self.assertIsNone(offer["priceObservationDate"])
                if offer["priceEUR"] is not None:
                    self.assertEqual(offer["priceStatus"], "undated")

    def test_snapshot_only_contains_matches_for_the_starter_catalog(self) -> None:
        snapshot = build_snapshot(
            load_fixture(), generated_at=TIMESTAMP, source_retrieved_at=TIMESTAMP
        )
        products = load_canonical_products().values()

        for retailer_id, retailer in snapshot["retailers"].items():
            for record in retailer["offers"]:
                offer = RetailerOffer.from_snapshot_record(retailer_id, record)
                self.assertTrue(any(is_equivalent(product, offer) for product in products))
                self.assertNotIn("Kattenvoer", record["name"])

    def test_missing_and_invalid_prices_remain_missing(self) -> None:
        snapshot = build_snapshot(
            load_fixture(), generated_at=TIMESTAMP, source_retrieved_at=TIMESTAMP
        )
        ah_missing = snapshot["retailers"]["ah"]["offers"][2]
        jumbo_invalid = snapshot["retailers"]["jumbo"]["offers"][1]
        self.assertIsNone(ah_missing["priceEUR"])
        self.assertEqual(ah_missing["priceStatus"], "missing")
        self.assertIsNone(jumbo_invalid["priceEUR"])
        self.assertEqual(jumbo_invalid["priceStatus"], "missing")

    def test_one_retailer_failure_keeps_its_last_snapshot(self) -> None:
        previous = build_snapshot(
            load_fixture(), generated_at=TIMESTAMP, source_retrieved_at=TIMESTAMP
        )
        previous["retailers"]["jumbo"]["offers"].append(
            {
                "id": "jumbo:irrelevant",
                "name": "Jumbo Kattenvoer",
                "priceEUR": 4.99,
                "priceStatus": "undated",
                "priceObservationDate": None,
            }
        )
        old_jumbo_offers = previous["retailers"]["jumbo"]["offers"]
        source_with_broken_jumbo = load_fixture()
        source_with_broken_jumbo[1]["d"] = "not-a-product-list"

        snapshot = build_snapshot(
            source_with_broken_jumbo,
            previous_snapshot=previous,
            generated_at="2026-12-23T12:00:00Z",
            source_retrieved_at="2026-12-23T12:00:00Z",
        )
        self.assertEqual(snapshot["retailers"]["ah"]["feed"]["status"], "undated")
        self.assertEqual(snapshot["retailers"]["jumbo"]["feed"]["status"], "stale")
        self.assertEqual(
            snapshot["retailers"]["jumbo"]["offers"], old_jumbo_offers[:-1]
        )
        self.assertNotIn(
            "Jumbo Kattenvoer",
            [offer["name"] for offer in snapshot["retailers"]["jumbo"]["offers"]],
        )

    def test_snapshot_write_is_validated_and_readable(self) -> None:
        snapshot = build_snapshot(
            load_fixture(), generated_at=TIMESTAMP, source_retrieved_at=TIMESTAMP
        )
        with self.subTest("valid snapshot writes atomically"):
            import tempfile

            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "snapshot.json"
                write_snapshot(snapshot, path)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), snapshot)


class DatasetFetchTests(unittest.TestCase):
    def test_request_has_identifiable_user_agent(self) -> None:
        captured = {}

        def opener(request, timeout):
            captured["user_agent"] = request.get_header("User-agent")
            captured["timeout"] = timeout
            return MockResponse(b'{"ok": true}')

        self.assertEqual(fetch_json("https://example.test/data.json", opener=opener), {"ok": True})
        self.assertEqual(captured["user_agent"], USER_AGENT)
        self.assertEqual(captured["timeout"], 30)

    def test_403_stops_without_retry(self) -> None:
        attempts = 0

        def opener(_request, timeout):
            nonlocal attempts
            attempts += 1
            raise HTTPError("https://example.test/data.json", 403, "Forbidden", {}, None)

        with self.assertRaisesRegex(FetchError, "403"):
            fetch_json("https://example.test/data.json", opener=opener)
        self.assertEqual(attempts, 1)

    def test_429_respects_retry_after_and_increases_wait(self) -> None:
        responses = [
            HTTPError("https://example.test/data.json", 429, "Too Many Requests", {"Retry-After": "10"}, None),
            HTTPError("https://example.test/data.json", 429, "Too Many Requests", {"Retry-After": "1"}, None),
            MockResponse(b'{"ok": true}'),
        ]
        waits: list[float] = []

        def opener(_request, timeout):
            response = responses.pop(0)
            if isinstance(response, HTTPError):
                raise response
            return response

        self.assertEqual(
            fetch_json(
                "https://example.test/data.json",
                opener=opener,
                sleep=waits.append,
                jitter=lambda _low, _high: 0.0,
            ),
            {"ok": True},
        )
        self.assertEqual(waits, [10.0, 20.0])

    def test_html_or_captcha_response_stops_without_retry(self) -> None:
        attempts = 0

        def opener(_request, timeout):
            nonlocal attempts
            attempts += 1
            return MockResponse(b"<html><title>Captcha</title></html>")

        with self.assertRaisesRegex(FetchError, "HTML/captcha"):
            fetch_json("https://example.test/data.json", opener=opener)
        self.assertEqual(attempts, 1)


if __name__ == "__main__":
    unittest.main()