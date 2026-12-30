from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ai_guide_mcp.chunking import SectionSource, chunk_section
from ai_guide_mcp.config import Settings


def _chunk(markdown: str, title: str = "Chapter 1", corpus: str = "source"):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "section.md"
        path.write_text(markdown, encoding="utf-8")
        settings = Settings(root=root, database=root / "db.sqlite3", model_cache=root / "models")
        source = SectionSource("book-0001", corpus, "book", "Book", title, path, "ch1")
        return chunk_section(source, settings)


class ChunkingTests(unittest.TestCase):
    def test_noise_sections_are_readable_but_not_indexed(self) -> None:
        text, chunks = _chunk("# Index\n\nagents, 12, 40\ntools, 51\n", title="Index")
        self.assertIn("agents", text)
        self.assertEqual(chunks, [])

    def test_small_regions_are_merged_with_a_neighbour(self) -> None:
        body = "Long paragraph about tool design. " * 20
        _, chunks = _chunk(f"# Tools\n\nShort intro.\n\n## Design\n\n{body}\n\n## Summary\n\nKeep tools small.\n")
        self.assertEqual(len(chunks), 1)
        self.assertIn("Short intro.", chunks[0].content)
        self.assertIn("Keep tools small.", chunks[0].content)

    def test_section_offset_points_at_the_chunk(self) -> None:
        first = "Alpha sentence about memory. " * 20
        second = "Beta sentence about evaluation. " * 20
        text, chunks = _chunk(f"# Chapter\n\n## One\n\n{first}\n\n## Two\n\n{second}\n")
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertTrue(text[chunk.section_offset :].startswith(chunk.content[:40]))


if __name__ == "__main__":
    unittest.main()
