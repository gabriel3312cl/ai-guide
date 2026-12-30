from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .config import Settings


@dataclass(frozen=True)
class SectionSource:
    section_id: str
    corpus: str
    book_id: str
    book_title: str
    section_title: str
    path: Path
    source_location: str


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    section_id: str
    corpus: str
    book_id: str
    book_title: str
    section_title: str
    path: str
    source_location: str
    heading: str
    page: int | None
    chunk_index: int
    section_offset: int
    content: str
    content_hash: str

    @property
    def embedding_text(self) -> str:
        labels = [
            f"Book: {self.book_title}",
            f"Section: {self.section_title}",
        ]
        if self.heading:
            labels.append(f"Heading: {self.heading}")
        labels.append(self.content)
        return "\n".join(labels)


# Secciones sin contenido consultable: se pueden leer con read_section, pero no generan fragmentos.
NOISE_SECTION_TITLES = frozenset(
    {
        "index",
        "contents",
        "table of contents",
        "brief contents",
        "cover",
        "cover page",
        "title page",
        "copyright",
        "copyright page",
        "colophon",
        "dedication",
    }
)
MIN_REGION_CHARS = 300


def is_noise_section(source: SectionSource) -> bool:
    return source.corpus == "source" and source.section_title.strip().lower() in NOISE_SECTION_TITLES


def _merge_small_regions(regions: list[tuple[str, str]], size: int) -> list[tuple[str, str]]:
    """Une regiones muy cortas con su vecina para no indexar fragmentos sin contexto."""
    merged: list[tuple[str, str]] = []
    carried = ""
    for index, (heading, body) in enumerate(regions):
        if carried:
            body = f"{carried}\n\n{body}"
            carried = ""
        if len(body) >= MIN_REGION_CHARS:
            merged.append((heading, body))
            continue
        leaf = heading.split(" > ")[-1]
        labelled = f"{leaf}\n{body}" if leaf else body
        next_heading = regions[index + 1][0] if index + 1 < len(regions) else None
        introduces_next = next_heading is not None and heading and next_heading.startswith(heading + " > ")
        if merged and not introduces_next and len(merged[-1][1]) + len(labelled) <= size:
            merged[-1] = (merged[-1][0], f"{merged[-1][1]}\n\n{labelled}")
        elif next_heading is not None:
            carried = labelled
        else:
            merged.append((heading, body))
    return merged


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---\n"):
        closing = text.find("\n---\n", 4)
        if closing >= 0:
            return text[closing + 5 :].lstrip()
    return text


def _title_from_markdown(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^#\s+(.+)$", text, flags=re.M)
    return match.group(1).strip() if match else path.stem.replace("-", " ").title()


def load_section_sources(settings: Settings) -> list[SectionSource]:
    catalog_path = settings.root / "knowledge" / "catalogo.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))["books"]
    sources: list[SectionSource] = []
    for book in catalog:
        for section in book["sections"]:
            sources.append(
                SectionSource(
                    section_id=section["id"],
                    corpus="source",
                    book_id=book["id"],
                    book_title=book["title"],
                    section_title=section["title"],
                    path=settings.root / "knowledge" / section["path"],
                    source_location=section["source_location"],
                )
            )

    supplemental = [
        (settings.root / "knowledge" / "guia", "guide", "project-guide", "Guía aplicada"),
        (settings.root / "docs" / "decisiones", "project", "project-decisions", "Decisiones del proyecto"),
        (settings.root / "docs" / "tareas", "project", "project-tasks", "Tareas del proyecto"),
    ]
    for directory, corpus, book_id, book_title in supplemental:
        for path in sorted(directory.glob("*.md")):
            relative = path.relative_to(settings.root)
            sources.append(
                SectionSource(
                    section_id=f"{corpus}-{path.stem}",
                    corpus=corpus,
                    book_id=book_id,
                    book_title=book_title,
                    section_title=_title_from_markdown(path),
                    path=path,
                    source_location=str(relative),
                )
            )

    specification = settings.root / "docs" / "especificacion-inmobiliaria.md"
    if specification.exists():
        sources.append(
            SectionSource(
                section_id="project-especificacion-inmobiliaria",
                corpus="project",
                book_id="project-specification",
                book_title="Especificación del proyecto",
                section_title=_title_from_markdown(specification),
                path=specification,
                source_location=str(specification.relative_to(settings.root)),
            )
        )
    return sources


def source_fingerprint(sources: list[SectionSource]) -> str:
    digest = hashlib.sha256()
    for source in sorted(sources, key=lambda item: item.section_id):
        digest.update(source.section_id.encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(source.path.read_bytes()).digest())
    return digest.hexdigest()


def _split_long_text(text: str, size: int, overlap: int) -> list[tuple[int, str]]:
    if len(text) <= size:
        return [(0, text.strip())] if text.strip() else []
    chunks: list[tuple[int, str]] = []
    start = 0
    while start < len(text):
        hard_end = min(len(text), start + size)
        end = hard_end
        if hard_end < len(text):
            floor = start + int(size * 0.6)
            candidates = [text.rfind("\n\n", floor, hard_end), text.rfind("\n", floor, hard_end), text.rfind(" ", floor, hard_end)]
            end = max(candidates)
            if end < floor:
                end = hard_end
        content = text[start:end].strip()
        if content:
            chunks.append((start, content))
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def chunk_section(source: SectionSource, settings: Settings) -> tuple[str, list[Chunk]]:
    raw = source.path.read_text(encoding="utf-8", errors="replace")
    text = _strip_frontmatter(raw).strip()
    headings: list[str] = []
    regions: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        body = "\n".join(buffer).strip()
        if body:
            regions.append((" > ".join(headings), body))
        buffer = []

    for line in text.splitlines():
        heading_match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading_match:
            flush()
            level = len(heading_match.group(1))
            headings[:] = headings[: level - 1]
            while len(headings) < level - 1:
                headings.append("")
            headings.append(heading_match.group(2).strip())
        else:
            buffer.append(line)
    flush()
    if is_noise_section(source):
        return text, []
    regions = _merge_small_regions(regions, settings.chunk_size)

    chunks: list[Chunk] = []
    chunk_index = 0
    section_offset = 0
    for heading, body in regions:
        for _, content in _split_long_text(body, settings.chunk_size, settings.chunk_overlap):
            chunk_index += 1
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            # Posición aproximada del fragmento en la sección, para leer su entorno con read_section.
            found = text.find(content[:80], section_offset)
            if found >= 0:
                section_offset = found
            page_matches = re.findall(r"<!--\s*source-page:\s*(\d+)\s*-->", text[:section_offset])
            page = int(page_matches[-1]) if page_matches else None
            chunk_id = f"{source.section_id}:{chunk_index:04d}:{content_hash[:12]}"
            chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    section_id=source.section_id,
                    corpus=source.corpus,
                    book_id=source.book_id,
                    book_title=source.book_title,
                    section_title=source.section_title,
                    path=str(source.path.relative_to(settings.root)),
                    source_location=source.source_location,
                    heading=heading,
                    page=page,
                    chunk_index=chunk_index,
                    section_offset=section_offset,
                    content=content,
                    content_hash=content_hash,
                )
            )
    return text, chunks


def build_chunks(settings: Settings) -> tuple[list[SectionSource], dict[str, str], list[Chunk]]:
    sources = load_section_sources(settings)
    contents: dict[str, str] = {}
    chunks: list[Chunk] = []
    for source in sources:
        content, section_chunks = chunk_section(source, settings)
        contents[source.section_id] = content
        chunks.extend(section_chunks)
    return sources, contents, chunks

