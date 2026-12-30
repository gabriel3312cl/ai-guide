from __future__ import annotations

import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
import sqlite_vec

from .chunking import Chunk, SectionSource, build_chunks, load_section_sources, source_fingerprint
from .config import Settings
from .embeddings import Embedder, Reranker


SearchMode = Literal["hybrid", "vector", "lexical"]
SCHEMA_VERSION = "2"


class EmbeddingProvider(Protocol):
    def passages(self, texts, batch_size: int = 64): ...
    def query(self, text: str) -> np.ndarray: ...


class RerankProvider(Protocol):
    def scores(self, query: str, passages: list[str]) -> list[float]: ...


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.enable_load_extension(True)
    sqlite_vec.load(connection)
    connection.enable_load_extension(False)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE sections (
            section_id TEXT PRIMARY KEY,
            corpus TEXT NOT NULL,
            book_id TEXT NOT NULL,
            book_title TEXT NOT NULL,
            section_title TEXT NOT NULL,
            path TEXT NOT NULL,
            source_location TEXT NOT NULL,
            content TEXT NOT NULL
        );
        CREATE TABLE chunks (
            rowid INTEGER PRIMARY KEY AUTOINCREMENT,
            chunk_id TEXT NOT NULL UNIQUE,
            section_id TEXT NOT NULL REFERENCES sections(section_id),
            corpus TEXT NOT NULL,
            book_id TEXT NOT NULL,
            book_title TEXT NOT NULL,
            section_title TEXT NOT NULL,
            path TEXT NOT NULL,
            source_location TEXT NOT NULL,
            heading TEXT NOT NULL,
            page INTEGER,
            chunk_index INTEGER NOT NULL,
            section_offset INTEGER NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            embedding BLOB NOT NULL
        );
        CREATE INDEX chunks_section_idx ON chunks(section_id, chunk_index);
        CREATE INDEX chunks_book_idx ON chunks(book_id);
        CREATE INDEX chunks_corpus_idx ON chunks(corpus);
        CREATE VIRTUAL TABLE chunks_fts USING fts5(
            chunk_id UNINDEXED,
            content,
            heading,
            section_title,
            book_title,
            tokenize='unicode61 remove_diacritics 2'
        );
        """
    )


def _vector_blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def _partial_path(settings: Settings) -> Path:
    return settings.database.with_name(settings.database.name + ".partial")


def _load_reusable_embeddings(settings: Settings, path: Path) -> dict[str, tuple[str, str, str, bytes]]:
    if not path.exists():
        return {}
    connection = None
    try:
        connection = connect(path)
        metadata = {row["key"]: row["value"] for row in connection.execute("SELECT key, value FROM metadata")}
        expected = {
            "schema_version": SCHEMA_VERSION,
            "model_name": settings.model_name,
            "dimensions": str(settings.dimensions),
            "chunk_size": str(settings.chunk_size),
            "chunk_overlap": str(settings.chunk_overlap),
        }
        if any(metadata.get(key) != value for key, value in expected.items()):
            return {}
        rows = connection.execute(
            "SELECT chunk_id, book_title, section_title, heading, embedding FROM chunks"
        )
        return {
            row["chunk_id"]: (
                row["book_title"],
                row["section_title"],
                row["heading"],
                bytes(row["embedding"]),
            )
            for row in rows
            if len(row["embedding"]) == settings.dimensions * 4
        }
    except (OSError, sqlite3.DatabaseError):
        return {}
    finally:
        if connection is not None:
            connection.close()


def build_database(settings: Settings, embedder: EmbeddingProvider | None = None) -> dict:
    sources, contents, chunks = build_chunks(settings)
    if not chunks:
        raise ValueError("No chunks were generated")
    settings.database.parent.mkdir(parents=True, exist_ok=True)
    # Una construcción interrumpida deja un archivo parcial cuyos embeddings se reaprovechan.
    partial = _partial_path(settings)
    reusable = _load_reusable_embeddings(settings, settings.database)
    reusable.update(_load_reusable_embeddings(settings, partial))
    partial.unlink(missing_ok=True)
    missing = [
        chunk
        for chunk in chunks
        if not (
            (cached := reusable.get(chunk.chunk_id))
            and cached[0] == chunk.book_title
            and cached[1] == chunk.section_title
            and cached[2] == chunk.heading
        )
    ]
    vector_stream = iter((embedder or Embedder(settings)).passages(chunk.embedding_text for chunk in missing)) if missing else iter(())
    reused_count = 0
    embedded_count = 0
    temporary = partial
    build_settings = {
        "schema_version": SCHEMA_VERSION,
        "model_name": settings.model_name,
        "dimensions": str(settings.dimensions),
        "chunk_size": str(settings.chunk_size),
        "chunk_overlap": str(settings.chunk_overlap),
    }
    connection = connect(temporary)
    try:
        _create_schema(connection)
        connection.executemany("INSERT INTO metadata VALUES (?, ?)", build_settings.items())
        connection.commit()
        for source in sources:
            connection.execute(
                "INSERT INTO sections VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    source.section_id,
                    source.corpus,
                    source.book_id,
                    source.book_title,
                    source.section_title,
                    str(source.path.relative_to(settings.root)),
                    source.source_location,
                    contents[source.section_id],
                ),
            )
        for index, chunk in enumerate(chunks, start=1):
            cached = reusable.get(chunk.chunk_id)
            if (
                cached
                and cached[0] == chunk.book_title
                and cached[1] == chunk.section_title
                and cached[2] == chunk.heading
            ):
                embedding = cached[3]
                reused_count += 1
            else:
                vector = next(vector_stream)
                if vector.shape != (settings.dimensions,):
                    raise ValueError(f"Embedding dimension {vector.shape} does not match {settings.dimensions}")
                embedding = _vector_blob(vector)
                embedded_count += 1
            connection.execute(
                """
                INSERT INTO chunks (
                    chunk_id, section_id, corpus, book_id, book_title, section_title,
                    path, source_location, heading, page, chunk_index, section_offset,
                    content, content_hash, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    chunk.section_id,
                    chunk.corpus,
                    chunk.book_id,
                    chunk.book_title,
                    chunk.section_title,
                    chunk.path,
                    chunk.source_location,
                    chunk.heading,
                    chunk.page,
                    chunk.chunk_index,
                    chunk.section_offset,
                    chunk.content,
                    chunk.content_hash,
                    embedding,
                ),
            )
            connection.execute(
                "INSERT INTO chunks_fts VALUES (?, ?, ?, ?, ?)",
                (chunk.chunk_id, chunk.content, chunk.heading, chunk.section_title, chunk.book_title),
            )
            if index % 250 == 0:
                connection.commit()
                print(
                    f"Indexed {index}/{len(chunks)} chunks "
                    f"({reused_count} reused, {embedded_count} embedded)",
                    file=sys.stderr,
                    flush=True,
                )
        metadata = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_fingerprint": source_fingerprint(sources),
            "section_count": str(len(sources)),
            "chunk_count": str(len(chunks)),
            "reused_chunk_count": str(reused_count),
            "embedded_chunk_count": str(embedded_count),
            "sqlite_vec_version": connection.execute("SELECT vec_version()").fetchone()[0],
        }
        connection.executemany("INSERT INTO metadata VALUES (?, ?)", metadata.items())
        connection.commit()
        connection.execute("PRAGMA optimize")
        connection.close()
        temporary.replace(settings.database)
        return {"status": "ok", **build_settings, **metadata}
    except BaseException:
        # El archivo parcial se conserva: la siguiente ejecución retoma desde ahí.
        connection.commit()
        connection.close()
        raise


def _fts_query(query: str) -> str:
    terms = re.findall(r"\w[\w.-]*", query, flags=re.UNICODE)[:16]
    return " OR ".join(f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms if len(term) > 1)


class LibraryStore:
    def __init__(
        self,
        settings: Settings,
        embedder: EmbeddingProvider | None = None,
        reranker: RerankProvider | None = None,
    ):
        self.settings = settings
        self._embedder = embedder
        self._reranker = reranker

    def _connection(self) -> sqlite3.Connection:
        if not self.settings.database.exists():
            raise FileNotFoundError(f"Vector index not found: {self.settings.database}. Run: uv run ai-guide-index build")
        return connect(self.settings.database)

    @property
    def embedder(self) -> EmbeddingProvider:
        if self._embedder is None:
            self._embedder = Embedder(self.settings)
        return self._embedder

    @property
    def reranker(self) -> RerankProvider:
        if self._reranker is None:
            self._reranker = Reranker(self.settings)
        return self._reranker

    @staticmethod
    def _filters(corpora: list[str] | None, book_ids: list[str] | None, alias: str = "c") -> tuple[str, list[str]]:
        conditions = []
        params: list[str] = []
        if corpora:
            conditions.append(f"{alias}.corpus IN ({','.join('?' for _ in corpora)})")
            params.extend(corpora)
        if book_ids:
            conditions.append(f"{alias}.book_id IN ({','.join('?' for _ in book_ids)})")
            params.extend(book_ids)
        return (" AND " + " AND ".join(conditions)) if conditions else "", params

    def _vector_search(self, query: str, limit: int, corpora: list[str] | None, book_ids: list[str] | None) -> list[dict]:
        vector = self.embedder.query(query)
        where, params = self._filters(corpora, book_ids)
        sql = f"""
            SELECT c.*, vec_distance_cosine(c.embedding, ?) AS distance
            FROM chunks c
            WHERE 1=1 {where}
            ORDER BY distance ASC
            LIMIT ?
        """
        with self._connection() as connection:
            rows = connection.execute(sql, [_vector_blob(vector), *params, limit]).fetchall()
        return [{**dict(row), "embedding": None} for row in rows]

    def _lexical_search(self, query: str, limit: int, corpora: list[str] | None, book_ids: list[str] | None) -> list[dict]:
        match = _fts_query(query)
        if not match:
            return []
        where, params = self._filters(corpora, book_ids)
        sql = f"""
            SELECT c.*, bm25(chunks_fts, 0.0, 1.0, 2.0, 3.0, 1.5) AS lexical_score
            FROM chunks_fts
            JOIN chunks c ON c.chunk_id = chunks_fts.chunk_id
            WHERE chunks_fts MATCH ? {where}
            ORDER BY lexical_score ASC
            LIMIT ?
        """
        with self._connection() as connection:
            rows = connection.execute(sql, [match, *params, limit]).fetchall()
        return [{**dict(row), "embedding": None} for row in rows]

    def search(
        self,
        query: str,
        limit: int = 5,
        mode: SearchMode = "hybrid",
        corpora: list[str] | None = None,
        book_ids: list[str] | None = None,
        rerank: bool = True,
    ) -> dict:
        query = query.strip()
        if not query:
            raise ValueError("query must not be empty")
        if len(query) > 1000:
            raise ValueError("query must contain at most 1000 characters")
        if not 1 <= limit <= 10:
            raise ValueError("limit must be between 1 and 10")
        if mode not in {"hybrid", "vector", "lexical"}:
            raise ValueError("mode must be hybrid, vector, or lexical")
        candidate_limit = max(30, limit * 6, self.settings.rerank_pool if rerank else 0)
        vector_rows = self._vector_search(query, candidate_limit, corpora, book_ids) if mode in {"hybrid", "vector"} else []
        lexical_rows = self._lexical_search(query, candidate_limit, corpora, book_ids) if mode in {"hybrid", "lexical"} else []

        merged: dict[str, dict] = {}
        for channel, rows, weight in (("vector", vector_rows, 0.65), ("lexical", lexical_rows, 0.35)):
            for rank, row in enumerate(rows, start=1):
                entry = merged.setdefault(row["chunk_id"], {"row": row, "score": 0.0, "ranks": {}})
                entry["score"] += weight / (60 + rank)
                entry["ranks"][channel] = rank
        ranked = sorted(merged.values(), key=lambda item: (-item["score"], item["row"]["chunk_id"]))
        if rerank and len(ranked) > 1:
            ranked = ranked[: self.settings.rerank_pool]
            passages = [
                f'{item["row"]["book_title"]} | {item["row"]["section_title"]}\n{item["row"]["content"]}'
                for item in ranked
            ]
            for item, score in zip(ranked, self.reranker.scores(query, passages)):
                item["rerank_score"] = score
            ranked.sort(key=lambda item: (-item["rerank_score"], item["row"]["chunk_id"]))
        results = []
        section_counts: dict[str, int] = {}
        for item in ranked:
            row = item["row"]
            if section_counts.get(row["section_id"], 0) >= 2:
                continue
            section_counts[row["section_id"]] = section_counts.get(row["section_id"], 0) + 1
            results.append(
                {
                    "chunk_id": row["chunk_id"],
                    "section_id": row["section_id"],
                    "corpus": row["corpus"],
                    "book_id": row["book_id"],
                    "book_title": row["book_title"],
                    "section_title": row["section_title"],
                    "heading": row["heading"],
                    "source_location": row["source_location"],
                    "path": row["path"],
                    "page": row["page"],
                    "section_offset": row["section_offset"],
                    "score": round(item["score"], 8),
                    "rerank_score": round(item["rerank_score"], 4) if "rerank_score" in item else None,
                    "ranks": item["ranks"],
                    "content": row["content"],
                }
            )
            if len(results) >= limit:
                break
        return {"query": query, "mode": mode, "reranked": rerank, "count": len(results), "results": results}

    def read_section(self, section_id: str, offset: int = 0, limit: int = 20000) -> dict:
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if not 500 <= limit <= 40000:
            raise ValueError("limit must be between 500 and 40000")
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM sections WHERE section_id = ?", (section_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown section_id: {section_id}")
        content = row["content"]
        end = min(len(content), offset + limit)
        return {
            "section_id": row["section_id"],
            "corpus": row["corpus"],
            "book_id": row["book_id"],
            "book_title": row["book_title"],
            "section_title": row["section_title"],
            "path": row["path"],
            "source_location": row["source_location"],
            "offset": offset,
            "end": end,
            "total_characters": len(content),
            "next_offset": end if end < len(content) else None,
            "content": content[offset:end],
        }

    def read_full_section(self, section_id: str) -> str:
        with self._connection() as connection:
            row = connection.execute("SELECT content FROM sections WHERE section_id = ?", (section_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown section_id: {section_id}")
        return row["content"]

    def list_books(self, corpus: str | None = None) -> dict:
        condition = "WHERE corpus = ?" if corpus else ""
        params = (corpus,) if corpus else ()
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT corpus, book_id, book_title,
                       COUNT(DISTINCT section_id) AS sections,
                       COUNT(*) AS chunks
                FROM chunks {condition}
                GROUP BY corpus, book_id, book_title
                ORDER BY corpus, book_title
                """,
                params,
            ).fetchall()
        return {"count": len(rows), "books": [dict(row) for row in rows]}

    def status(self) -> dict:
        if not self.settings.database.exists():
            return {"status": "missing", "database": str(self.settings.database)}
        with self._connection() as connection:
            metadata = {row["key"]: row["value"] for row in connection.execute("SELECT key, value FROM metadata")}
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        current_sources = load_section_sources(self.settings)
        current_fingerprint = source_fingerprint(current_sources)
        return {
            "status": "ok" if integrity == "ok" else "corrupt",
            "database": str(self.settings.database),
            "integrity": integrity,
            "stale": current_fingerprint != metadata.get("source_fingerprint"),
            **metadata,
        }
