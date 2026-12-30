#!/usr/bin/env python3
"""Build a private, searchable Markdown library from EPUB and PDF sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urldefrag

from lxml import etree
from pypdf import PdfReader


TOPICS = {
    "ingenieria-de-software": [
        "software engineering", "maintainability", "code review", "refactoring", "legacy code", "technical debt",
    ],
    "arquitectura-de-software": [
        "software architecture", "architectural", "modularity", "coupling", "cohesion", "monolith", "microservices",
    ],
    "diseno-y-patrones": [
        "design pattern", "solid", "dependency injection", "inversion of control", "composition", "abstraction",
    ],
    "ddd-y-modelado": [
        "domain-driven", "bounded context", "aggregate", "ubiquitous language", "domain model", "value object",
    ],
    "sistemas-distribuidos": [
        "distributed system", "consensus", "replication", "partition", "consistency", "availability", "fault tolerance",
    ],
    "eventos-mensajeria-y-streaming": [
        "event-driven", "message broker", "event stream", "kafka", "queue", "idempotency", "exactly-once",
    ],
    "datos-y-bases-de-datos": [
        "database", "postgresql", "sql", "indexing", "query optimization", "transaction", "data model",
    ],
    "python": [
        "python", "cpython", "pytest", "asyncio", "type hint", "gil", "python package",
    ],
    "django-y-apis": [
        "django", "django rest framework", "web api", "rest api", "http api", "serializer", "openapi",
    ],
    "javascript-typescript-y-web": [
        "javascript", "typescript", "react", "browser", "web performance", "frontend", "accessibility",
    ],
    "testing-y-calidad": [
        "software testing", "unit test", "integration test", "test-driven", "end-to-end", "test double", "property-based",
    ],
    "rendimiento-y-capacidad": [
        "performance", "profiling", "latency", "throughput", "capacity planning", "benchmark", "bpf",
    ],
    "requisitos-producto-y-ux": [
        "software requirement", "user experience", "usability", "user interface", "accessibility", "product design",
    ],
    "arquitectura-de-agentes": ["agent architecture", "agentic", "workflow", "orchestration", "multi-agent", "planning"],
    "herramientas": ["tool use", "tools", "function calling", "api call", "tool calling"],
    "contexto-y-memoria": ["context window", "memory", "conversation state", "long-term memory", "short-term memory"],
    "recuperacion-rag": ["retrieval", "rag", "embedding", "vector database", "knowledge base"],
    "evaluacion": ["evaluation", "evals", "benchmark", "test set", "metrics"],
    "seguridad": [
        "security", "prompt injection", "guardrail", "privacy", "authorization", "authentication", "sql injection",
    ],
    "observabilidad": ["observability", "tracing", "monitoring", "logging", "telemetry"],
    "despliegue-y-operacion": ["deployment", "production", "latency", "cost", "reliability"],
    "ajuste-y-eficiencia": ["fine-tuning", "finetuning", "quantization", "distillation", "inference efficiency"],
}


def slugify(value: str, fallback: str = "seccion") -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value[:72] or fallback


def disambiguate_book_id(base_id: str, record: dict, source_hash: str, used_ids: set[str]) -> str:
    """Return a stable ID for a distinct book whose normalized title already exists."""
    author = next(iter(record.get("authors") or []), "")
    suffix = slugify(author, fallback=source_hash[:12])[:24]
    max_base_length = max(1, 72 - len(suffix) - 1)
    candidate = f"{base_id[:max_base_length].rstrip('-')}-{suffix}"
    if candidate not in used_ids:
        return candidate
    hash_suffix = source_hash[:12]
    max_base_length = max(1, 72 - len(hash_suffix) - 1)
    return f"{base_id[:max_base_length].rstrip('-')}-{hash_suffix}"


def edition_identity_keys(record: dict) -> set[tuple[str, tuple[str, ...], str]]:
    """Return strong metadata keys used to detect repackaged copies of one edition."""
    normalize = lambda value: re.sub(
        r"[^a-z0-9]+",
        "",
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").lower(),
    )
    title = normalize(record.get("title", ""))
    authors = tuple(sorted(normalize(author) for author in record.get("authors") or [] if normalize(author)))
    if not title or not authors:
        return set()
    return {
        (title, authors, identifier)
        for raw_identifier in record.get("identifiers") or []
        if (identifier := normalize(raw_identifier))
    }


def clean_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def canonical_title(source: Path, value: str) -> str:
    title = clean_text(value)
    title = re.sub(r"\s*\((?:for\b.*|[^)]+['’]s Library)\)\s*$", "", title, flags=re.I)
    if re.fullmatch(r"[0-9a-f]{20,}", title, flags=re.I):
        title = clean_text(source.stem.split(" -- ")[0])
    return title


def filename_metadata(source: Path) -> tuple[str, list[str]]:
    """Return title and authors from the file name when the source declares none."""
    parts = source.stem.split(" -- ")
    if len(parts) > 1:
        return parts[0], [parts[1]]
    match = re.fullmatch(r"(.+?)\s*\(([^()]+)\)\s*\([^()]*z-lib[^()]*\)", source.stem)
    if match:
        return clean_text(match[1]), [clean_text(match[2])]
    return parts[0], []


def supersedes_edition(record: dict, kept: dict) -> bool:
    """A repackaged copy replaces the kept one only when it declares a later date."""
    return (record.get("date") or "")[:10] > (kept.get("date") or "")[:10]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def unique_path(base: Path) -> Path:
    if not base.exists():
        return base
    index = 2
    while True:
        candidate = base.with_name(f"{base.stem}-{index}{base.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


class MarkdownConverter:
    BLOCKS = {"p", "div", "section", "article", "aside", "header", "footer", "figure", "figcaption", "address"}

    def __init__(self, doc_path: str, opf_base: str, link_map: dict[str, str], resource_paths: set[str]):
        self.doc_path = doc_path
        self.opf_base = opf_base
        self.link_map = link_map
        aliases: dict[str, set[str]] = defaultdict(set)
        for source_path, markdown_path in link_map.items():
            source_name = PurePosixPath(source_path).name.lower()
            aliases[source_name].add(markdown_path)
            aliases[PurePosixPath(source_name).stem].add(markdown_path)
        self.link_aliases = {
            alias: next(iter(paths))
            for alias, paths in aliases.items()
            if len(paths) == 1
        }
        self.resource_paths = resource_paths
        self.code_blocks = 0
        self.tables = 0
        self.images = 0

    @staticmethod
    def tag(node) -> str:
        return etree.QName(node).localname.lower() if isinstance(node.tag, str) else ""

    def resolved_path(self, target: str) -> tuple[str, str]:
        raw_path, fragment = urldefrag(unquote(target))
        if not raw_path:
            return self.doc_path, fragment
        joined = posixpath.normpath(posixpath.join(posixpath.dirname(self.doc_path), raw_path))
        return joined, fragment

    def link(self, target: str, image: bool = False) -> str:
        target = re.sub(r"^[a-z]+https://", "https://", target, flags=re.I)
        target = re.sub(r"^[a-z]+http://", "http://", target, flags=re.I)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, flags=re.I):
            return target
        if re.match(r"^[a-z0-9.-]+\.[a-z]{2,}(?:[/:?#]|$)", target, flags=re.I):
            return f"https://{target}"
        resolved, fragment = self.resolved_path(target)
        if resolved.startswith("/"):
            return ""
        if not image and resolved in self.link_map:
            base = self.link_map[resolved]
        elif not image and PurePosixPath(resolved).suffix.lower() in {".htm", ".html", ".xhtml"}:
            name = PurePosixPath(resolved).name.lower()
            stem = PurePosixPath(name).stem
            base = self.link_aliases.get(name) or self.link_aliases.get(stem)
            if not base:
                return ""
        elif resolved == self.doc_path and fragment:
            base = ""
        elif resolved in self.resource_paths:
            try:
                relative = str(PurePosixPath(resolved).relative_to(PurePosixPath(self.opf_base or ".")))
            except ValueError:
                relative = resolved
            base = f"../recursos/{quote(relative, safe='/') }"
        else:
            return ""
        return f"{base}#{quote(fragment, safe=':_-.')}" if fragment else base

    def inline(self, node) -> str:
        tag = self.tag(node)
        before = node.text or ""
        children = "".join(self.render(child, inline=True) + (child.tail or "") for child in node)
        content = before + children
        if tag in {"strong", "b"}:
            return f"**{content.strip()}**"
        if tag in {"em", "i"}:
            return f"*{content.strip()}*"
        if tag == "code":
            return f"`{content.strip()}`"
        if tag == "a":
            href = node.get("href", "")
            label = clean_text(content) or href
            converted = self.link(href) if href else ""
            return f"[{label}]({converted})" if converted else label
        if tag == "img":
            src = node.get("src", "")
            alt = clean_text(node.get("alt")) or Path(unquote(src)).name
            if src:
                self.images += 1
                return f"![{alt}]({self.link(src, image=True)})"
            return ""
        if tag == "br":
            return "  \n"
        if tag == "sup":
            return f"^{content.strip()}^"
        if tag == "sub":
            return f"~{content.strip()}~"
        return content

    def table(self, node) -> str:
        rows = []
        for tr in node.xpath(".//*[local-name()='tr']"):
            cells = [clean_text("".join(cell.itertext())).replace("|", "\\|") for cell in tr.xpath("./*[local-name()='th' or local-name()='td']")]
            if cells:
                rows.append(cells)
        if not rows:
            return clean_text(" ".join(node.itertext())) + "\n\n"
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        output = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
        output.extend("| " + " | ".join(row) + " |" for row in rows[1:])
        self.tables += 1
        return "\n".join(output) + "\n\n"

    def list_block(self, node, ordered: bool, level: int = 0) -> str:
        lines = []
        items = [child for child in node if self.tag(child) == "li"]
        for index, item in enumerate(items, start=1):
            marker = f"{index}." if ordered else "-"
            pieces = []
            nested = []
            if item.text:
                pieces.append(item.text)
            for child in item:
                if self.tag(child) in {"ul", "ol"}:
                    nested.append(self.list_block(child, self.tag(child) == "ol", level + 1).rstrip())
                else:
                    pieces.append(self.render(child, inline=True))
                if child.tail:
                    pieces.append(child.tail)
            lines.append(f"{'  ' * level}{marker} {clean_text(''.join(pieces))}")
            lines.extend(nested)
        return "\n".join(lines) + "\n\n"

    def render(self, node, inline: bool = False) -> str:
        tag = self.tag(node)
        if tag in {"script", "style", "svg"}:
            return ""
        if inline or tag in {"strong", "b", "em", "i", "code", "a", "img", "br", "span", "sup", "sub"}:
            return self.inline(node)
        if re.fullmatch(r"h[1-6]", tag):
            level = int(tag[1])
            return f"{'#' * level} {clean_text(''.join(node.itertext()))}\n\n"
        if tag == "pre":
            code = "".join(node.itertext()).strip("\n")
            fence = "````" if "```" in code else "```"
            self.code_blocks += 1
            return f"{fence}\n{code}\n{fence}\n\n"
        if tag == "table":
            return self.table(node)
        if tag in {"ul", "ol"}:
            return self.list_block(node, tag == "ol")
        if tag == "blockquote":
            text = clean_text(" ".join(node.itertext()))
            return "\n".join(f"> {line}" for line in text.splitlines()) + "\n\n"
        content = (node.text or "") + "".join(self.render(child) + (child.tail or "") for child in node)
        if tag in self.BLOCKS:
            content = clean_text(content) if "\n" not in content else content.strip()
            return f"{content}\n\n" if content else ""
        return content

    def convert(self, root) -> str:
        body = root.xpath("//*[local-name()='body']")
        root_node = body[0] if body else root
        content = (root_node.text or "") + "".join(self.render(child) + (child.tail or "") for child in root_node)
        content = re.sub(r"[ \t]+\n", "\n", content)
        content = re.sub(r"\n{3,}", "\n\n", content)
        return content.strip() + "\n"


def xml_from_zip(archive: zipfile.ZipFile, name: str):
    parser = etree.XMLParser(recover=True, huge_tree=True)
    return etree.fromstring(archive.read(name), parser=parser)


def epub_package(archive: zipfile.ZipFile) -> str:
    try:
        container = xml_from_zip(archive, "META-INF/container.xml")
        roots = container.xpath("//*[local-name()='rootfile']/@full-path")
        if roots:
            return roots[0]
    except KeyError:
        pass
    candidates = [name for name in archive.namelist() if name.lower().endswith(".opf")]
    if not candidates:
        raise ValueError("EPUB without OPF package")
    return candidates[0]


def epub_toc(archive: zipfile.ZipFile, manifest: dict[str, dict], opf_base: str) -> dict[str, str]:
    mapping = {}
    toc_items = [item for item in manifest.values() if "nav" in item["properties"].split()]
    toc_items += [item for item in manifest.values() if item["media_type"] == "application/x-dtbncx+xml"]
    for item in toc_items:
        path = posixpath.normpath(posixpath.join(opf_base, item["href"]))
        try:
            root = xml_from_zip(archive, path)
        except Exception:
            continue
        if item["media_type"] == "application/x-dtbncx+xml":
            for navpoint in root.xpath("//*[local-name()='navPoint']"):
                src = navpoint.xpath("./*[local-name()='content']/@src")
                label = navpoint.xpath("./*[local-name()='navLabel']/*[local-name()='text']/text()")
                if src and label:
                    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), urldefrag(unquote(src[0]))[0]))
                    mapping.setdefault(resolved, clean_text(label[0]))
        else:
            for anchor in root.xpath("//*[local-name()='nav']//*[local-name()='a']"):
                href = anchor.get("href")
                if href:
                    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), urldefrag(unquote(href))[0]))
                    mapping.setdefault(resolved, clean_text(" ".join(anchor.itertext())))
    return mapping


def extract_epub(
    source: Path,
    library_root: Path,
    book_slug_override: str | None = None,
) -> tuple[dict, dict, list[dict]]:
    with zipfile.ZipFile(source) as archive:
        opf_path = epub_package(archive)
        opf_base = posixpath.dirname(opf_path)
        root = xml_from_zip(archive, opf_path)

        def meta(name: str) -> list[str]:
            return [clean_text(value) for value in root.xpath(f"//*[local-name()='metadata']/*[local-name()='{name}']/text()") if clean_text(value)]

        title = canonical_title(source, (meta("title") or [filename_metadata(source)[0]])[0])
        authors = meta("creator") or filename_metadata(source)[1]
        book_slug = book_slug_override or slugify(title)
        book_root = library_root / book_slug
        chapters_root = book_root / "capitulos"
        resources_root = book_root / "recursos"
        chapters_root.mkdir(parents=True, exist_ok=True)
        resources_root.mkdir(parents=True, exist_ok=True)

        manifest = {}
        for item in root.xpath("//*[local-name()='manifest']/*[local-name()='item']"):
            manifest[item.get("id")] = {
                "href": unquote(item.get("href", "")),
                "media_type": item.get("media-type", ""),
                "properties": item.get("properties", ""),
            }
        spine = [item.get("idref") for item in root.xpath("//*[local-name()='spine']/*[local-name()='itemref']")]
        toc = epub_toc(archive, manifest, opf_base)

        docs = []
        for idref in spine:
            item = manifest.get(idref)
            if not item:
                continue
            source_path = posixpath.normpath(posixpath.join(opf_base, item["href"]))
            if item["media_type"] not in {"application/xhtml+xml", "text/html"}:
                continue
            try:
                parsed = xml_from_zip(archive, source_path)
                heading = parsed.xpath("(//*[local-name()='h1' or local-name()='h2' or local-name()='title'])[1]")
                detected = clean_text(" ".join(heading[0].itertext())) if heading else ""
            except Exception:
                detected = ""
            chapter_title = toc.get(source_path) or detected or Path(item["href"]).stem
            docs.append({"source_path": source_path, "title": chapter_title})

        link_map = {}
        used_names = set()
        for index, doc in enumerate(docs, start=1):
            base_name = f"{index:04d}-{slugify(doc['title'])}.md"
            name = base_name
            suffix = 2
            while name in used_names:
                name = f"{Path(base_name).stem}-{suffix}.md"
                suffix += 1
            used_names.add(name)
            doc["filename"] = name
            link_map[doc["source_path"]] = name

        resource_items = [item for item in manifest.values() if item["media_type"] not in {"application/xhtml+xml", "text/html", "application/x-dtbncx+xml"}]
        copied = 0
        copied_images = 0
        copied_resource_paths = set()
        missing_resources = []
        for item in resource_items:
            archive_path = posixpath.normpath(posixpath.join(opf_base, item["href"]))
            try:
                payload = archive.read(archive_path)
            except KeyError:
                missing_resources.append(archive_path)
                continue
            target = resources_root / item["href"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            copied_resource_paths.add(archive_path)
            copied += 1
            if item["media_type"].startswith("image/"):
                copied_images += 1

        sections = []
        errors = []
        total_chars = total_code = total_tables = total_image_refs = 0
        for index, doc in enumerate(docs, start=1):
            section_id = f"{book_slug}-epub-{index:04d}"
            target = chapters_root / doc["filename"]
            try:
                parsed = xml_from_zip(archive, doc["source_path"])
                converter = MarkdownConverter(doc["source_path"], opf_base, link_map, copied_resource_paths)
                body = converter.convert(parsed)
                frontmatter = (
                    "---\n"
                    f"id: {section_id}\n"
                    f"book: {json.dumps(title, ensure_ascii=False)}\n"
                    f"section: {json.dumps(doc['title'], ensure_ascii=False)}\n"
                    f"source_format: epub\n"
                    f"source_path: {json.dumps(doc['source_path'], ensure_ascii=False)}\n"
                    f"spine_position: {index}\n"
                    "---\n\n"
                )
                target.write_text(frontmatter + body, encoding="utf-8")
                chars = len(clean_text(body))
                total_chars += chars
                total_code += converter.code_blocks
                total_tables += converter.tables
                total_image_refs += converter.images
                sections.append({
                    "id": section_id,
                    "title": doc["title"],
                    "path": str(target.relative_to(library_root.parent)),
                    "source_location": doc["source_path"],
                    "characters": chars,
                })
            except Exception as exc:
                errors.append({"source": doc["source_path"], "error": str(exc)})

        book_index = [f"# {title}", "", f"Autores: {', '.join(authors) if authors else 'No declarados en el EPUB'}", "", "## Secciones", ""]
        book_index.extend(f"- [{section['title']}](capitulos/{Path(section['path']).name}) (`{section['id']}`)" for section in sections)
        (book_root / "INDEX.md").write_text("\n".join(book_index) + "\n", encoding="utf-8")

        record = {
            "id": book_slug,
            "title": title,
            "authors": authors,
            "publisher": (meta("publisher") or [None])[0],
            "date": (meta("date") or [None])[0],
            "language": (meta("language") or [None])[0],
            "identifiers": meta("identifier"),
            "format": "epub",
            "source_file": str(source),
            "sha256": sha256(source),
            "index": str((book_root / "INDEX.md").relative_to(library_root.parent)),
            "sections": sections,
        }
        coverage = {
            "book_id": book_slug,
            "format": "epub",
            "spine_items": len(spine),
            "extractable_spine_documents": len(docs),
            "extracted_sections": len(sections),
            "nonempty_sections": sum(section["characters"] > 0 for section in sections),
            "manifest_resources": len(resource_items),
            "copied_resources": copied,
            "manifest_images": sum(item["media_type"].startswith("image/") for item in resource_items),
            "copied_images": copied_images,
            "image_references_in_markdown": total_image_refs,
            "code_blocks": total_code,
            "tables": total_tables,
            "text_characters": total_chars,
            "missing_resources": missing_resources,
            "errors": errors,
            "complete": len(sections) == len(docs) and not errors and not missing_resources,
        }
        return record, coverage, sections


def flatten_outline(reader: PdfReader):
    output = []

    def walk(items, level=0):
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
            else:
                try:
                    page = reader.get_destination_page_number(item) + 1
                    output.append({"title": clean_text(getattr(item, "title", str(item))), "page": page, "level": level})
                except Exception:
                    continue

    walk(reader.outline)
    return output


def pdf_segments(reader: PdfReader, outline: list[dict]) -> list[dict]:
    # Top-level destinations correspond to chapters or major document sections.
    # Lower levels remain searchable inside the extracted chapter text.
    selected = [entry for entry in outline if entry["level"] == 0]
    selected.sort(key=lambda item: (item["page"], item["level"]))
    deduped = []
    for entry in selected:
        if deduped and deduped[-1]["page"] == entry["page"]:
            if entry["level"] >= deduped[-1]["level"]:
                deduped[-1] = entry
        else:
            deduped.append(entry)
    starts = []
    if not deduped or deduped[0]["page"] > 1:
        starts.append({"title": "Front matter", "page": 1, "level": 0})
    starts.extend(deduped)
    if not starts:
        starts = [{"title": "Documento completo", "page": 1, "level": 0}]
    segments = []
    for index, entry in enumerate(starts):
        next_page = starts[index + 1]["page"] if index + 1 < len(starts) else len(reader.pages) + 1
        end = max(entry["page"], next_page - 1)
        segments.append({"title": entry["title"], "start_page": entry["page"], "end_page": min(end, len(reader.pages))})
    return segments


def extract_pdf(
    source: Path,
    library_root: Path,
    book_slug_override: str | None = None,
) -> tuple[dict, dict, list[dict]]:
    reader = PdfReader(str(source))
    metadata = reader.metadata or {}
    fallback_title, fallback_authors = filename_metadata(source)
    title = canonical_title(source, clean_text(metadata.get("/Title")) or fallback_title)
    if title.startswith("Enhancing LLM Performance"):
        title = "Enhancing LLM Performance: Efficacy, Fine-Tuning, and Inference Techniques"
    authors = [clean_text(metadata.get("/Author"))] if clean_text(metadata.get("/Author")) else fallback_authors
    book_slug = book_slug_override or slugify(title)
    book_root = library_root / book_slug
    chapters_root = book_root / "capitulos"
    resources_root = book_root / "recursos"
    chapters_root.mkdir(parents=True, exist_ok=True)
    resources_root.mkdir(parents=True, exist_ok=True)

    outline = flatten_outline(reader)
    segments = pdf_segments(reader, outline)
    page_text = {}
    page_errors = []
    image_errors = []
    image_count = 0
    with tempfile.TemporaryDirectory(prefix="ai-guide-pdf-") as temporary:
        text_path = Path(temporary) / "document.txt"
        try:
            subprocess.run(["pdftotext", "-layout", str(source), str(text_path)], check=True, capture_output=True, text=True)
            extracted_pages = text_path.read_text(encoding="utf-8", errors="replace").split("\f")
            if extracted_pages and not extracted_pages[-1].strip():
                extracted_pages.pop()
            for page_number in range(1, len(reader.pages) + 1):
                page_text[page_number] = extracted_pages[page_number - 1] if page_number <= len(extracted_pages) else ""
            if len(extracted_pages) != len(reader.pages):
                page_errors.append({"error": f"pdftotext returned {len(extracted_pages)} page segments for {len(reader.pages)} PDF pages"})
        except Exception as exc:
            page_errors.append({"error": f"pdftotext failed: {exc}"})
            for page_number, page in enumerate(reader.pages, start=1):
                try:
                    page_text[page_number] = page.extract_text() or ""
                except Exception as page_exc:
                    page_text[page_number] = ""
                    page_errors.append({"page": page_number, "error": str(page_exc)})

    reviews_path = source.parent / "pdf-page-reviews.json"
    reviews = json.loads(reviews_path.read_text(encoding="utf-8")) if reviews_path.exists() else {}
    review = reviews.get(source.name, {})
    if review and review["sha256"] != sha256(source):
        raise ValueError(f"PDF page review hash mismatch: {source.name}")
    textless_page_reviews = []
    transcribed_pages = []
    for raw_page, item in review.get("pages", {}).items():
        page_number = int(raw_page)
        if page_number not in page_text or clean_text(page_text[page_number]):
            raise ValueError(f"Page review does not match a textless page: {page_number}")
        if item["kind"] == "transcription" and clean_text(item.get("text")):
            page_text[page_number] = item["text"]
            transcribed_pages.append(page_number)
        elif item["kind"] in {"blank", "cover"}:
            textless_page_reviews.append({"page": page_number, "kind": item["kind"]})
        else:
            raise ValueError(f"Invalid PDF page review: {page_number}")

    # Preserve compressed images and their companion streams without decoding them.
    with tempfile.TemporaryDirectory(prefix="ai-guide-pdf-images-") as temporary:
        try:
            prefix = Path(temporary) / "image"
            subprocess.run(["pdfimages", "-all", "-p", str(source), str(prefix)],
                           check=True, capture_output=True, text=True)
            image_numbers = {}
            page_image_counts = defaultdict(int)
            for extracted in sorted(Path(temporary).iterdir()):
                match = re.fullmatch(r"image-(\d+)-(\d+)(\..+)", extracted.name)
                if not match:
                    raise ValueError(f"Unexpected pdfimages output: {extracted.name}")
                page_number, source_number = int(match[1]), int(match[2])
                key = (page_number, source_number)
                if key not in image_numbers:
                    page_image_counts[page_number] += 1
                    image_numbers[key] = page_image_counts[page_number]
                target = resources_root / f"pagina-{page_number:04d}-imagen-{image_numbers[key]:02d}{match[3]}"
                shutil.move(str(extracted), target)
            image_count = len(image_numbers)
        except Exception as exc:
            image_errors.append({"error": f"pdfimages failed: {exc}"})

    sections = []
    total_chars = 0
    used_names = set()
    for index, segment in enumerate(segments, start=1):
        name = f"{index:04d}-{slugify(segment['title'])}.md"
        if name in used_names:
            name = f"{Path(name).stem}-{segment['start_page']}.md"
        used_names.add(name)
        target = chapters_root / name
        section_id = f"{book_slug}-pdf-{segment['start_page']:04d}-{segment['end_page']:04d}"
        chunks = []
        for page_number in range(segment["start_page"], segment["end_page"] + 1):
            transcription = "<!-- manually transcribed from source image -->\n\n" if page_number in transcribed_pages else ""
            chunks.append(f"<!-- source-page: {page_number} -->\n\n{transcription}{page_text.get(page_number, '').strip()}")
            page_images = sorted(resources_root.glob(f"pagina-{page_number:04d}-imagen-*") )
            if page_images:
                chunks.append("\n".join(
                    ("!" if item.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif"} else "")
                    + f"[Recurso extraído de la página {page_number}](../recursos/{item.name})"
                    for item in page_images
                ))
        body = "\n\n".join(chunk for chunk in chunks if chunk.strip()) + "\n"
        frontmatter = (
            "---\n"
            f"id: {section_id}\n"
            f"book: {json.dumps(title, ensure_ascii=False)}\n"
            f"section: {json.dumps(segment['title'], ensure_ascii=False)}\n"
            "source_format: pdf\n"
            f"source_pages: {segment['start_page']}-{segment['end_page']}\n"
            "---\n\n"
        )
        target.write_text(frontmatter + body, encoding="utf-8")
        chars = len(clean_text(body))
        total_chars += chars
        sections.append({
            "id": section_id,
            "title": segment["title"],
            "path": str(target.relative_to(library_root.parent)),
            "source_location": f"pages {segment['start_page']}-{segment['end_page']}",
            "characters": chars,
        })

    book_index = [f"# {title}", "", f"Autores: {', '.join(authors) if authors else 'No declarados en el PDF'}", "", "## Secciones", ""]
    book_index.extend(f"- [{section['title']}](capitulos/{Path(section['path']).name}) (`{section['id']}`, {section['source_location']})" for section in sections)
    (book_root / "INDEX.md").write_text("\n".join(book_index) + "\n", encoding="utf-8")

    record = {
        "id": book_slug,
        "title": title,
        "authors": authors,
        "publisher": None,
        "date": None,
        "language": None,
        "identifiers": [],
        "format": "pdf",
        "source_file": str(source),
        "sha256": sha256(source),
        "index": str((book_root / "INDEX.md").relative_to(library_root.parent)),
        "sections": sections,
    }
    coverage = {
        "book_id": book_slug,
        "format": "pdf",
        "pages": len(reader.pages),
        "text_extraction_engine": "pdftotext -layout",
        "pages_with_text": sum(bool(clean_text(value)) for value in page_text.values()),
        "pages_without_text": [number for number, text in page_text.items() if not clean_text(text)],
        "textless_page_reviews": textless_page_reviews,
        "transcribed_pages": transcribed_pages,
        "outline_entries": len(outline),
        "extracted_sections": len(sections),
        "nonempty_sections": sum(section["characters"] > 0 for section in sections),
        "extracted_images": image_count,
        "image_extraction_engine": "pdfimages -all -p",
        "text_characters": total_chars,
        "page_errors": page_errors,
        "image_errors": image_errors,
        "complete": len(page_text) == len(reader.pages) and not page_errors and not image_errors,
    }
    return record, coverage, sections


def build_topic_index(catalog: list[dict], knowledge_root: Path) -> dict[str, list[dict]]:
    results = defaultdict(list)
    for book in catalog:
        for section in book["sections"]:
            path = knowledge_root / section["path"]
            text = path.read_text(encoding="utf-8", errors="replace")
            lower = text.lower()
            for topic, terms in TOPICS.items():
                hits = sum(lower.count(term) for term in terms)
                if hits:
                    results[topic].append({
                        "book_id": book["id"],
                        "section_id": section["id"],
                        "title": section["title"],
                        "path": section["path"],
                        "hits": hits,
                    })
    for matches in results.values():
        matches.sort(key=lambda item: (-item["hits"], item["book_id"], item["section_id"]))
    return dict(results)


def write_indexes(catalog: list[dict], coverage: list[dict], omitted: list[dict], knowledge_root: Path):
    topics = build_topic_index(catalog, knowledge_root)
    index_lines = [
        "# Biblioteca de ingeniería de software e IA",
        "",
        "Biblioteca privada extraída desde los archivos de `books/`. Los resúmenes e índices orientan la consulta; los capítulos conservan el texto fuente extraído y referencias estables.",
        "",
        "## Libros",
        "",
    ]
    for book in catalog:
        authors = ", ".join(book["authors"]) or "autor no declarado"
        index_lines.append(f"- [{book['title']}]({book['index']}) - {authors}; {len(book['sections'])} secciones; `{book['id']}`")
    index_lines.extend(["", "## Índices transversales", ""])
    for topic in TOPICS:
        index_lines.append(f"- [{topic.replace('-', ' ').title()}](temas/{topic}.md)")
    index_lines.extend([
        "",
        "## Guía aplicada",
        "",
        "- [Arquitectura del agente inmobiliario](guia/arquitectura.md)",
        "- [Herramientas y acciones de negocio](guia/herramientas.md)",
        "- [Contexto, memoria y recuperación](guia/contexto-y-memoria.md)",
        "- [Evaluación, seguridad y operación](guia/evaluacion-y-seguridad.md)",
        "- [Uso práctico de la base vectorial y el MCP](guia/mcp-y-busqueda-vectorial.md)",
    ])
    index_lines.extend([
        "",
        "## Verificación",
        "",
        "- `catalogo.json`: metadatos, hash SHA-256, secciones e identificadores.",
        "- `cobertura-extraccion.json`: cobertura, recursos, errores y estado de completitud.",
        "- `fuentes-omitidas.json`: duplicados y archivos que no pudieron extraerse.",
        "- `scripts/build_library.py`: regeneración determinista desde `books/`.",
        "",
    ])
    (knowledge_root / "INDEX.md").write_text("\n".join(index_lines), encoding="utf-8")

    topics_root = knowledge_root / "temas"
    topics_root.mkdir(parents=True, exist_ok=True)
    for topic, terms in TOPICS.items():
        lines = [f"# {topic.replace('-', ' ').title()}", "", f"Términos del índice: {', '.join(f'`{term}`' for term in terms)}.", "", "Resultados ordenados por coincidencias; valida el pasaje original antes de adoptar una recomendación.", ""]
        for match in topics.get(topic, [])[:80]:
            lines.append(f"- [{match['title']}](../{match['path']}) - `{match['section_id']}` ({match['hits']} coincidencias)")
        (topics_root / f"{topic}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    generated_at = datetime.now(timezone.utc).isoformat()
    (knowledge_root / "catalogo.json").write_text(json.dumps({"generated_at": generated_at, "books": catalog}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (knowledge_root / "cobertura-extraccion.json").write_text(json.dumps({
        "generated_at": generated_at,
        "summary": {
            "source_books": len(catalog),
            "complete_books": sum(item["complete"] for item in coverage),
            "extracted_sections": sum(item["extracted_sections"] for item in coverage),
            "text_characters": sum(item["text_characters"] for item in coverage),
            "errors": sum(len(item.get("errors", [])) + len(item.get("page_errors", [])) + len(item.get("image_errors", [])) for item in coverage),
            "omitted_sources": len(omitted),
        },
        "books": coverage,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (knowledge_root / "fuentes-omitidas.json").write_text(json.dumps({
        "generated_at": generated_at,
        "summary": {
            "omitted_sources": len(omitted),
            "duplicates": sum(
                item["reason"] in {"duplicate-content", "duplicate-edition"}
                for item in omitted
            ),
            "duplicate_editions": sum(item["reason"] == "duplicate-edition" for item in omitted),
            "errors": sum(item["reason"] == "extraction-error" for item in omitted),
            "duplicate_book_ids": sum(item["reason"] == "duplicate-book-id" for item in omitted),
        },
        "sources": omitted,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def replace_generated_library(staged_knowledge: Path, knowledge_root: Path) -> None:
    generated = [
        "libros",
        "temas",
        "INDEX.md",
        "catalogo.json",
        "cobertura-extraccion.json",
        "fuentes-omitidas.json",
    ]
    backup_root = staged_knowledge.parent / "backup"
    backup_root.mkdir()
    installed: list[Path] = []
    backed_up: list[tuple[Path, Path]] = []
    try:
        for name in generated:
            target = knowledge_root / name
            if target.exists():
                backup = backup_root / name
                os.replace(target, backup)
                backed_up.append((target, backup))
        for name in generated:
            staged = staged_knowledge / name
            if staged.exists():
                target = knowledge_root / name
                os.replace(staged, target)
                installed.append(target)
    except Exception:
        for target in reversed(installed):
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
        for target, backup in reversed(backed_up):
            os.replace(backup, target)
        raise


def integrate_official_catalog(knowledge_root: Path) -> None:
    """Expose web collections through the existing source-catalog MCP contract."""
    official = knowledge_root / "oficial" / "catalogo.json"
    catalog_path = knowledge_root / "catalogo.json"
    if not official.exists() or not catalog_path.exists():
        return
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    books = [book for book in catalog["books"] if book.get("format") != "web"]
    collections = json.loads(official.read_text(encoding="utf-8"))["collections"]
    catalog["books"] = books + [{**collection, "format": "web"} for collection in collections]
    catalog["generated_at"] = datetime.now(timezone.utc).isoformat()
    temporary = catalog_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, catalog_path)
    index = knowledge_root / "INDEX.md"
    if index.exists() and "oficial/INDEX.md" not in index.read_text(encoding="utf-8"):
        with index.open("a", encoding="utf-8") as stream:
            stream.write("\n## Documentación oficial\n\n- [Apple, Google y accesibilidad W3C](oficial/INDEX.md)\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--books", type=Path, default=Path("books"))
    parser.add_argument("--knowledge", type=Path, default=Path("knowledge"))
    args = parser.parse_args()
    sources = sorted([*args.books.glob("*.epub"), *args.books.glob("*.pdf")], key=lambda path: path.name.lower())
    args.knowledge.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ai-guide-build-", dir=args.knowledge.parent) as temporary:
        temporary_root = Path(temporary)
        staged_knowledge = temporary_root / "knowledge"
        staged_library = staged_knowledge / "libros"
        staged_library.mkdir(parents=True)
        catalog = []
        coverage = []
        omitted = []
        seen_hashes: dict[str, Path] = {}
        seen_ids: dict[str, Path] = {}
        seen_editions: dict[tuple[str, tuple[str, ...], str], Path] = {}

        for index, source in enumerate(sources, start=1):
            source_hash = sha256(source)
            if source_hash in seen_hashes:
                omitted.append({
                    "source_file": str(source),
                    "sha256": source_hash,
                    "reason": "duplicate-content",
                    "duplicate_of": str(seen_hashes[source_hash]),
                })
                print(f"Skipping duplicate {source.name}", flush=True)
                continue
            seen_hashes[source_hash] = source
            print(f"Extracting {source.name}", flush=True)
            item_root = temporary_root / "items" / f"{index:04d}"
            item_library = item_root / "libros"
            item_library.mkdir(parents=True)
            try:
                extractor = extract_epub if source.suffix.lower() == ".epub" else extract_pdf
                record, report, _ = extractor(source, item_library)
                edition_keys = edition_identity_keys(record)
                duplicate_edition = next(
                    (seen_editions[key] for key in edition_keys if key in seen_editions),
                    None,
                )
                kept = next(
                    (item for item in catalog if item["source_file"] == str(duplicate_edition)),
                    None,
                )
                if kept is not None and supersedes_edition(record, kept):
                    omitted.append({
                        "source_file": kept["source_file"],
                        "sha256": kept["sha256"],
                        "reason": "duplicate-edition",
                        "book_id": kept["id"],
                        "duplicate_of": str(source),
                    })
                    shutil.rmtree(staged_library / kept["id"])
                    catalog.remove(kept)
                    coverage[:] = [item for item in coverage if item["book_id"] != kept["id"]]
                    del seen_ids[kept["id"]]
                    for key in [key for key, value in seen_editions.items() if value == duplicate_edition]:
                        del seen_editions[key]
                    print(f"Superseding older edition {duplicate_edition.name}", flush=True)
                elif duplicate_edition is not None:
                    omitted.append({
                        "source_file": str(source),
                        "sha256": source_hash,
                        "reason": "duplicate-edition",
                        "book_id": record["id"],
                        "duplicate_of": str(duplicate_edition),
                    })
                    shutil.rmtree(item_root)
                    print(f"Skipping duplicate edition {source.name}", flush=True)
                    continue
                if record["id"] in seen_ids:
                    original_id = record["id"]
                    alternate_id = disambiguate_book_id(
                        original_id,
                        record,
                        source_hash,
                        set(seen_ids),
                    )
                    shutil.rmtree(item_root)
                    item_library.mkdir(parents=True)
                    record, report, _ = extractor(
                        source,
                        item_library,
                        book_slug_override=alternate_id,
                    )
                    print(
                        f"Disambiguated book ID {original_id} as {alternate_id}",
                        flush=True,
                    )
                source_book_root = item_library / record["id"]
                if not source_book_root.exists():
                    raise RuntimeError(f"Extractor did not create expected directory: {source_book_root}")
                shutil.move(str(source_book_root), staged_library / record["id"])
                seen_ids[record["id"]] = source
                for edition_key in edition_keys:
                    seen_editions[edition_key] = source
                catalog.append(record)
                coverage.append(report)
                shutil.rmtree(item_root)
            except Exception as exc:
                omitted.append({
                    "source_file": str(source),
                    "sha256": source_hash,
                    "reason": "extraction-error",
                    "error": f"{type(exc).__name__}: {exc}",
                })
                shutil.rmtree(item_root, ignore_errors=True)
                print(f"Skipping unreadable source {source.name}: {exc}", flush=True)

        if not catalog:
            raise RuntimeError("No books could be extracted; the existing library was preserved")
        write_indexes(catalog, coverage, omitted, staged_knowledge)
        replace_generated_library(staged_knowledge, args.knowledge)
        integrate_official_catalog(args.knowledge)
        print(json.dumps({
            "books": len(catalog),
            "complete": sum(item["complete"] for item in coverage),
            "sections": sum(item["extracted_sections"] for item in coverage),
            "omitted": len(omitted),
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
