import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from pypdf import PdfWriter

from scripts.build_library import (
    disambiguate_book_id,
    edition_identity_keys,
    extract_pdf,
    filename_metadata,
    supersedes_edition,
)
from scripts import validate_library


def test_disambiguates_same_title_with_author() -> None:
    result = disambiguate_book_id(
        "ai-security-engineering",
        {"authors": ["Ashish Rajan"]},
        "a" * 64,
        {"ai-security-engineering"},
    )

    assert result == "ai-security-engineering-ashish-rajan"


def test_disambiguation_falls_back_to_hash_when_author_id_is_taken() -> None:
    result = disambiguate_book_id(
        "ai-security-engineering",
        {"authors": ["Ashish Rajan"]},
        "abcdef123456" + "0" * 52,
        {"ai-security-engineering", "ai-security-engineering-ashish-rajan"},
    )

    assert result == "ai-security-engineering-abcdef123456"


def test_edition_identity_ignores_typographic_apostrophe_variants() -> None:
    straight = edition_identity_keys(
        {
            "title": "The Developer's Playbook",
            "authors": ["Steve Wilson"],
            "identifiers": ["978-1-09816-220-7"],
        }
    )
    curly = edition_identity_keys(
        {
            "title": "The Developer’s Playbook",
            "authors": ["Steve Wilson"],
            "identifiers": ["9781098162207"],
        }
    )

    assert straight == curly


def test_pdf_page_reviews_preserve_transcription_and_textless_coverage(tmp_path) -> None:
    source = tmp_path / "scanned.pdf"
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=200, height=200)
    writer.write(source)
    (tmp_path / "pdf-page-reviews.json").write_text(json.dumps({source.name: {
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "pages": {
            "1": {"kind": "cover"},
            "2": {"kind": "transcription", "text": "Recovered scanned content."},
            "3": {"kind": "blank"},
        },
    }}))

    _, coverage, sections = extract_pdf(source, tmp_path / "knowledge" / "libros")

    assert coverage["complete"]
    assert coverage["pages_with_text"] == 1
    assert coverage["pages_without_text"] == [1, 3]
    assert coverage["transcribed_pages"] == [2]
    assert coverage["textless_page_reviews"] == [
        {"page": 1, "kind": "cover"}, {"page": 3, "kind": "blank"},
    ]
    chapter = (tmp_path / "knowledge" / sections[0]["path"]).read_text()
    assert "<!-- source-page: 2 -->\n\n<!-- manually transcribed from source image -->\n\nRecovered scanned content." in chapter


def test_pdf_page_reviews_reject_changed_source(tmp_path) -> None:
    source = tmp_path / "changed.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(source)
    (tmp_path / "pdf-page-reviews.json").write_text(json.dumps({source.name: {
        "sha256": "stale-hash", "pages": {"1": {"kind": "blank"}},
    }}))

    with pytest.raises(ValueError, match="PDF page review hash mismatch"):
        extract_pdf(source, tmp_path / "knowledge" / "libros")


def test_pdf_images_preserve_native_streams_and_companions(tmp_path, monkeypatch) -> None:
    source = tmp_path / "images.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(source)
    original_run = subprocess.run

    def extract_native_images(command, **kwargs):
        if command[0] != "pdfimages":
            return original_run(command, **kwargs)
        prefix = Path(command[-1])
        for suffix in ("jp2", "jb2e", "jb2g"):
            prefix.with_name(f"image-001-000.{suffix}").write_bytes(suffix.encode())
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", extract_native_images)
    record, coverage, sections = extract_pdf(source, tmp_path / "knowledge" / "libros")

    assert coverage["complete"]
    assert coverage["extracted_images"] == 1
    root = tmp_path / "knowledge"
    chapter = (root / sections[0]["path"]).read_text()
    for suffix in ("jp2", "jb2e", "jb2g"):
        resource = root / "libros" / record["id"] / "recursos" / f"pagina-0001-imagen-01.{suffix}"
        assert resource.read_bytes() == suffix.encode()
        assert f"[Recurso extraído de la página 1](../recursos/{resource.name})" in chapter
        assert f"![Recurso extraído de la página 1](../recursos/{resource.name})" not in chapter


@pytest.mark.parametrize("reviewed,expected_status", [(False, 1), (True, 0)])
def test_validation_requires_review_for_every_textless_page(tmp_path, monkeypatch, reviewed, expected_status) -> None:
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    (tmp_path / "books").mkdir()
    source = tmp_path / "books" / "source.pdf"
    source.write_bytes(b"source bytes")
    (knowledge / "catalogo.json").write_text(json.dumps({"books": [{
        "source_file": "books/source.pdf", "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "sections": [],
    }]}))
    (knowledge / "fuentes-omitidas.json").write_text(json.dumps({"sources": []}))
    (knowledge / "cobertura-extraccion.json").write_text(json.dumps({
        "summary": {"complete_books": 1}, "books": [{
            "book_id": "source", "complete": True, "pages": 2, "pages_with_text": 1,
            "pages_without_text": [2],
            "textless_page_reviews": [{"page": 2, "kind": "blank"}] if reviewed else [],
        }],
    }))
    monkeypatch.setattr(validate_library, "ROOT", tmp_path)
    monkeypatch.setattr(validate_library, "KNOWLEDGE", knowledge)

    assert validate_library.main() == expected_status


def test_filename_metadata_reads_both_archive_naming_schemes() -> None:
    assert filename_metadata(Path("books/Google Prompt Engineering (Lee Boonstra) (z-library.sk, 1lib.sk, z-lib.sk).pdf")) == (
        "Google Prompt Engineering", ["Lee Boonstra"],
    )
    assert filename_metadata(Path("books/Personal Financial -- Rachel S_ Siegel; Carol Yacht -- 2014.pdf")) == (
        "Personal Financial", ["Rachel S_ Siegel; Carol Yacht"],
    )
    assert filename_metadata(Path("books/untitled.pdf")) == ("untitled", [])


def test_only_a_later_dated_copy_supersedes_a_kept_edition() -> None:
    final = {"date": "2025-09-23T00:00:00+00:00"}
    early_release = {"date": "2024-10-15"}

    assert supersedes_edition(final, early_release)
    assert not supersedes_edition(early_release, final)
    assert not supersedes_edition({"date": None}, early_release)
    assert not supersedes_edition(final, dict(final))
