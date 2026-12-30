import hashlib
import json
from pathlib import Path

import pytest

from ai_guide_mcp.chunking import load_section_sources
from ai_guide_mcp.config import Settings
from scripts.import_official_guides import (
    COLLECTIONS, allowed, canonical_url, html_markdown, section_key, validate_snapshot,
)
from scripts.build_library import integrate_official_catalog
from scripts import import_official_guides


def test_crawl_stays_in_official_scope_and_normalizes_apple_links():
    collection = COLLECTIONS[0]
    url = canonical_url("https://developer.apple.com/design/Human-Interface-Guidelines/accessibility.md#motion")
    assert url == "https://developer.apple.com/design/human-interface-guidelines/accessibility"
    assert allowed(url, collection)
    assert not allowed("https://developer.apple.com/design/human-interface-guidelines-fake/page", collection)
    assert not allowed("https://example.org/design/human-interface-guidelines/page", collection)
    assert not allowed(url + "/image.png", collection)
    assert not allowed("https://www.w3.org/WAI/WCAG22/Understanding/{{ trUrl }}.html", COLLECTIONS[3])
    assert canonical_url("https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum#intent") == (
        "https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html")


def test_html_extraction_preserves_guidance_tables_code_and_absolute_links():
    title, text, links = html_markdown("""<html><head><title>Ignored</title></head><body>
    <nav>Global navigation</nav><main><h1>Keyboard interaction</h1>
    <nav>Local navigation</nav><script>executeNothing()</script>
    <p>Use <strong>Tab</strong> to move focus between controls. Read <a href="../names/">naming guidance</a>.</p>
    <table><tr><th>Key</th><th>Action</th></tr><tr><td>Escape</td><td>Close dialog</td></tr></table>
    <pre><code>&lt;button&gt;Save&lt;/button&gt;</code></pre></main></body></html>""",
        "https://www.w3.org/WAI/ARIA/apg/practices/keyboard/")
    assert title == "Keyboard interaction"
    assert "navigation" not in text
    assert "executeNothing" not in text
    assert "**Tab**" in text
    assert "| Escape | Close dialog |" in text
    assert "<button>Save</button>" in text
    assert "https://www.w3.org/WAI/ARIA/apg/practices/names/" in links
    assert "[naming guidance](https://www.w3.org/WAI/ARIA/apg/practices/names/)" in text


def test_html_extraction_rejects_javascript_shell():
    with pytest.raises(ValueError, match="JavaScript shell"):
        html_markdown("<body>This website requires JavaScript.</body>", "https://m3.material.io/")


def test_wcag_fallback_uses_unambiguous_official_source_at_a_fixed_revision(monkeypatch):
    def fetch(url):
        if url.endswith("/commits/main"):
            return b'{"sha":"abc123"}', url
        if "git/trees/abc123" in url:
            return json.dumps({"tree": [{"path": "understanding/22/target-size-minimum.html", "type": "blob"}]}).encode(), url
        assert url == "https://raw.githubusercontent.com/w3c/wcag/abc123/understanding/22/target-size-minimum.html"
        return b"<h1>Target size</h1>", url

    monkeypatch.setattr(import_official_guides, "fetch", fetch)
    raw, download_url = import_official_guides.wcag_repository_document(
        "https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum")
    assert raw == b"<h1>Target size</h1>"
    assert "/abc123/" in download_url


def test_repository_import_covers_documents_beyond_collection_seeds(tmp_path, monkeypatch):
    collection = COLLECTIONS[4]
    urls = [collection["seeds"][0], collection["seeds"][1] + "dialog-modal/",
            collection["seeds"][1] + "dialog-modal/examples/dialog.html"]
    routes = {url: f"https://raw.githubusercontent.com/w3c/aria-practices/fixed/{index}.html"
              for index, url in enumerate(urls)}
    monkeypatch.setattr(import_official_guides, "apg_repository_routes", lambda: (routes, "fixed"))
    raw = ("<main><h1>Dialog guidance</h1><p>Keep keyboard focus inside the modal dialog and "
           "return focus to its invoking control when it closes.</p></main>").encode()
    monkeypatch.setattr(import_official_guides, "fetch", lambda url: (raw, url))
    target = tmp_path / "oficial"
    target.mkdir()
    result = import_official_guides.import_collection(collection, target, "2026-10-22T00:00:00Z", 1)
    assert {section["source_location"] for section in result["sections"]} == set(urls)
    assert result["content_version"] == "fixed"
    assert not result["unavailable"]


def test_wcag_version_templates_use_selected_edition_and_preserve_example_dates():
    raw = b"WCAG {{ versionDecimal }}: /WCAG{{ version }}/; Recommendation XX Month Year."
    assert import_official_guides.wcag_source_html(raw) == "WCAG 2.2: /WCAG22/; Recommendation XX Month Year."


def test_official_manifest_loads_as_source_and_detects_snapshot_corruption(tmp_path):
    knowledge = tmp_path / "knowledge"
    official = knowledge / "oficial"
    official.mkdir(parents=True)
    (knowledge / "catalogo.json").write_text('{"books": []}')
    collection = COLLECTIONS[0]
    url = collection["seeds"][0] + "/accessibility"
    section_id = section_key(collection, url)
    raw, markdown = official / "source.txt", official / "accessibility.md"
    raw.write_text("original source")
    markdown.write_text("# Accessibility\n\nGuidance from the original source.")
    section = {"id": section_id, "title": "Accessibility", "path": "oficial/accessibility.md",
               "source_location": url, "raw_path": "oficial/source.txt",
               "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
               "markdown_sha256": hashlib.sha256(markdown.read_bytes()).hexdigest()}
    (official / "catalogo.json").write_text(json.dumps({"collections": [{
        "id": collection["id"], "title": collection["title"], "sections": [section],
    }]}))
    settings = Settings(root=tmp_path, database=tmp_path / "index.sqlite3", model_cache=tmp_path)
    integrate_official_catalog(knowledge)
    integrate_official_catalog(knowledge)  # Refreshes must not duplicate sources.
    sources = load_section_sources(settings)
    assert len(sources) == 1
    assert sources[0].corpus == "source"
    assert sources[0].book_id == "apple-human-interface-guidelines"
    assert sources[0].source_location == url
    assert not validate_snapshot(knowledge)
    raw.write_text("changed source")
    assert "missing or changed official source" in validate_snapshot(knowledge)[0]
