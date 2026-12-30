#!/usr/bin/env python3
"""Validate source coverage, stable IDs, hashes, and local Markdown links."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urldefrag


ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "knowledge"


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def main() -> int:
    failures = []
    all_sources = json.loads((KNOWLEDGE / "catalogo.json").read_text(encoding="utf-8"))["books"]
    catalog = [book for book in all_sources if book.get("format") != "web"]
    coverage = json.loads((KNOWLEDGE / "cobertura-extraccion.json").read_text(encoding="utf-8"))
    omitted_report = json.loads((KNOWLEDGE / "fuentes-omitidas.json").read_text(encoding="utf-8"))
    omitted = omitted_report["sources"]
    sources = sorted([*ROOT.glob("books/*.epub"), *ROOT.glob("books/*.pdf")])
    catalog_sources = {str(ROOT / book["source_file"]) for book in catalog}
    omitted_sources = {str(ROOT / item["source_file"]) for item in omitted}
    actual_sources = {str(source) for source in sources}
    if catalog_sources & omitted_sources:
        failures.append("a source appears in both catalog and omitted-source report")
    if catalog_sources | omitted_sources != actual_sources:
        failures.append(
            f"catalog plus omitted report covers {len(catalog_sources | omitted_sources)} sources "
            f"but books/ has {len(actual_sources)}"
        )

    section_ids = set()
    for book in catalog:
        source = ROOT / book["source_file"]
        if not source.exists():
            failures.append(f"missing source: {source}")
        elif digest(source) != book["sha256"]:
            failures.append(f"hash mismatch: {source}")
        for section in book["sections"]:
            if section["id"] in section_ids:
                failures.append(f"duplicate section id: {section['id']}")
            section_ids.add(section["id"])
            path = KNOWLEDGE / section["path"]
            if not path.exists():
                failures.append(f"missing section: {path}")
            elif section["id"] not in path.read_text(encoding="utf-8", errors="replace")[:1000]:
                failures.append(f"section metadata does not contain id: {path}")

    for report in coverage["books"]:
        if not report["complete"]:
            failures.append(f"incomplete extraction: {report['book_id']}")
        if report.get("copied_resources") != report.get("manifest_resources"):
            failures.append(f"resource mismatch: {report['book_id']}")
        if report.get("pages") != report.get("pages_with_text"):
            missing = report.get("pages_without_text", [])
            reviewed = [item["page"] for item in report.get("textless_page_reviews", [])
                        if item["kind"] in {"blank", "cover"}]
            if (len(missing) != report["pages"] - report["pages_with_text"]
                    or len(set(missing)) != len(missing)
                    or sorted(missing) != sorted(reviewed)):
                failures.append(f"unreviewed pages without text: {report['book_id']}")

    for item in omitted:
        source = ROOT / item["source_file"]
        if not source.exists():
            failures.append(f"missing omitted source: {source}")
        elif digest(source) != item["sha256"]:
            failures.append(f"hash mismatch for omitted source: {source}")

    link_pattern = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    for markdown in KNOWLEDGE.rglob("*.md"):
        text = markdown.read_text(encoding="utf-8", errors="replace")
        text_without_code = re.sub(r"```.*?```", "", text, flags=re.S)
        text_without_code = re.sub(r"`[^`\n]*`", "", text_without_code)
        for raw in link_pattern.findall(text_without_code):
            target = raw.strip().split(" ", 1)[0].strip("<>")
            if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
                continue
            if not any(marker in target for marker in ("/", ".", "#")):
                continue
            local, _ = urldefrag(unquote(target))
            if not local:
                continue
            resolved = (markdown.parent / local).resolve()
            if not resolved.exists():
                failures.append(f"broken link: {markdown.relative_to(ROOT)} -> {target}")

    for guide in (KNOWLEDGE / "guia").glob("*.md"):
        text = guide.read_text(encoding="utf-8")
        cited = re.findall(r"`([a-z0-9][a-z0-9-]+-(?:epub|pdf)-[0-9-]+)`", text)
        for section_id in cited:
            if section_id not in section_ids:
                failures.append(f"unknown stable id in {guide.relative_to(ROOT)}: {section_id}")

    # Official web snapshots have their own manifest and retained original responses.
    if __package__:
        from .import_official_guides import validate_snapshot
    else:
        from import_official_guides import validate_snapshot
    failures.extend(validate_snapshot(KNOWLEDGE))

    if failures:
        print("VALIDATION FAILED")
        for failure in failures[:100]:
            print(f"- {failure}")
        if len(failures) > 100:
            print(f"- ... and {len(failures) - 100} more")
        return 1
    print(json.dumps({
        "status": "ok",
        "sources": len(sources),
        "books": len(catalog),
        "sections": len(section_ids),
        "markdown_files": len(list(KNOWLEDGE.rglob("*.md"))),
        "complete_books": coverage["summary"]["complete_books"],
        "omitted_sources": len(omitted),
        "official_collections": sum(book.get("format") == "web" for book in all_sources),
        "official_sections": sum(len(book["sections"]) for book in all_sources
                                 if book.get("format") == "web"),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
