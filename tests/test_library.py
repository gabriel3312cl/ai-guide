from __future__ import annotations

import unittest

from ai_guide_mcp.config import get_settings
from ai_guide_mcp.store import LibraryStore


class LibraryStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.store = LibraryStore(get_settings())

    def test_index_is_healthy_and_current(self) -> None:
        status = self.store.status()
        self.assertEqual(status["status"], "ok")
        self.assertEqual(status["integrity"], "ok")
        self.assertFalse(status["stale"])
        self.assertGreater(int(status["section_count"]), 128)

    def test_lexical_search_returns_expected_section(self) -> None:
        response = self.store.search("context precision context recall", limit=5, mode="lexical")
        section_ids = [result["section_id"] for result in response["results"]]
        self.assertIn("ai-engineering-epub-0011", section_ids)

    def test_read_section_paginates_without_losing_content(self) -> None:
        first = self.store.read_section("project-0003-agendamiento", offset=0, limit=500)
        self.assertEqual(first["offset"], 0)
        if first["next_offset"] is not None:
            second = self.store.read_section(
                "project-0003-agendamiento", offset=first["next_offset"], limit=500
            )
            self.assertEqual(second["offset"], first["end"])
            self.assertNotEqual(first["content"], second["content"])

    def test_filters_limit_results_to_requested_corpus(self) -> None:
        response = self.store.search("agente herramientas memoria", limit=5, corpora=["guide"])
        self.assertTrue(response["results"])
        self.assertTrue(all(result["corpus"] == "guide" for result in response["results"]))

    def test_catalog_includes_broad_software_engineering_sources(self) -> None:
        response = self.store.list_books(corpus="source")
        book_ids = {book["book_id"] for book in response["books"]}
        self.assertGreaterEqual(response["count"], 100)
        self.assertIn("fundamentals-of-software-architecture", book_ids)
        self.assertIn("fluent-python-2nd-edition", book_ids)
        self.assertIn("effective-software-testing-a-developer-s-guide", book_ids)

    def test_non_ai_engineering_content_is_searchable(self) -> None:
        response = self.store.search(
            "bounded context aggregate ubiquitous language",
            limit=10,
            mode="hybrid",
            corpora=["source"],
        )
        self.assertTrue(response["results"])
        self.assertTrue(
            any("domain" in result["book_title"].lower() for result in response["results"])
        )


if __name__ == "__main__":
    unittest.main()
