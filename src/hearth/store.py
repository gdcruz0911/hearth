from __future__ import annotations

import functools
import sqlite3
import tempfile
import threading
from pathlib import Path

from .chunking import CHUNKING_VERSION
from .domain import (
    CollectionHealth,
    Chunk,
    ChunkInspection,
    DocumentInspection,
    ExtractedPage,
    ImportedDocument,
    PageInspection,
    SourceAttention,
)


# Stamped in SQLite's user_version when this code creates or migrates a database, so an older Hearth, such as one a rollback
# returned to, refuses a database a newer one changed instead of guessing at it (ADR-0038). An unstamped database is one no
# release has migrated yet; it is opened as it is and stamped only by a migration.
SCHEMA_VERSION = 1


class NewerDatabaseError(ValueError):
    """Raised for a database a newer Hearth has migrated; nothing is read from or written to it."""


def _newer(path: Path, found: int) -> str:
    return (f"{path} was migrated by a newer Hearth (schema {found}; this one understands {SCHEMA_VERSION}), so this Hearth will not open it.\n"
            "Next: use the newer Hearth, or restore the backup the update made before migrating")


def current_database_problem(path: Path) -> str | None:
    """Why opening `path` would not use it as it is, or None when it is a Hearth database that needs no change.

    Read-only: opening a database creates or migrates its schema, so a chosen file is compared with a fresh one first, and
    anything missing, whether it is not Hearth's or is older than this code, is reported instead of written (ADR-0038).
    """
    if not path.is_file():
        return f"{path} does not exist."
    with tempfile.TemporaryDirectory() as scratch:
        fresh = SQLiteStore(Path(scratch) / "fresh.sqlite")
        expected = _schema(fresh._connection)
        fresh.close()
    try:
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            found = _schema(connection)
            version = connection.execute("PRAGMA user_version").fetchone()[0]
        finally:
            connection.close()
    except sqlite3.DatabaseError:
        return f"{path} is not an SQLite database."
    if version > SCHEMA_VERSION:
        return _newer(path, version).split("\n")[0]
    missing = sorted(f"{table}.{column}" if column else table for table, column in expected - found)
    if missing:
        return f"{path} is not a current Hearth database; it lacks {', '.join(missing[:5])}{' and more' if len(missing) > 5 else ''}."
    return None


def _schema(connection: sqlite3.Connection) -> set[tuple[str, str]]:
    """Every named table, index, and trigger, and every column of each table, as (name, column or "")."""
    names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")]
    tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    columns = {(table, row[1]) for table in tables for row in connection.execute(f'PRAGMA table_info("{table}")')}
    return {(name, "") for name in names} | columns


def _locked(method):
    """Runs one store call under the store's lock, since the web server's threads share one connection."""
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


class SQLiteStore:
    """Authoritative local metadata store. Retrieval indexes are derived data."""

    def __init__(self, database_path: Path):
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(database_path, check_same_thread=False)
        self._connection.execute("PRAGMA busy_timeout = 5000")  # wait out another process's write instead of failing
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        version = self._connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._connection.close()
            raise NewerDatabaseError(_newer(database_path, version))
        self._create_schema()

    @_locked
    def close(self) -> None:
        self._connection.close()

    @_locked
    def replace_document(
        self,
        path: Path,
        pages: tuple[ExtractedPage, ...],
        chunks_by_page: dict[int, list[tuple[str, int, int]]],
        source_fingerprint: str,
        source_size: int,
        source_mtime_ns: int,
    ) -> int:
        with self._connection:
            self._connection.execute("DELETE FROM documents WHERE canonical_path = ?", (str(path),))
            document_id = self._connection.execute(
                """INSERT INTO documents
                (canonical_path, display_name, source_fingerprint, source_size, source_mtime_ns,
                 chunking_version)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (str(path), path.name, source_fingerprint, source_size, source_mtime_ns, CHUNKING_VERSION),
            ).lastrowid
            for page in pages:
                page_id = self._connection.execute(
                    """INSERT INTO pages (document_id, page_number, section, extraction_method, ocr_confidence)
                    VALUES (?, ?, ?, ?, ?)""",
                    (document_id, page.page_number, page.section, page.extraction_method, page.ocr_confidence),
                ).lastrowid
                self._connection.executemany(
                    """INSERT INTO chunks (page_id, text, char_start, char_end)
                    VALUES (?, ?, ?, ?)""",
                    [(page_id, text, start, end) for text, start, end in chunks_by_page[page.page_number]],
                )
        return int(document_id)

    @_locked
    def remove_document(self, path: Path) -> bool:
        with self._connection:
            result = self._connection.execute("DELETE FROM documents WHERE canonical_path = ?", (str(path),))
        return result.rowcount == 1

    @_locked
    def remove_document_by_id(self, document_id: int) -> bool:
        """Remove one local collection record without touching its source file."""
        with self._connection:
            result = self._connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        return result.rowcount == 1

    @_locked
    def list_documents(self) -> list[ImportedDocument]:
        rows = self._connection.execute(
            """SELECT documents.id, documents.display_name, COUNT(DISTINCT pages.id) AS page_count,
            COUNT(chunks.id) AS chunk_count
            FROM documents
            LEFT JOIN pages ON pages.document_id = documents.id
            LEFT JOIN chunks ON chunks.page_id = pages.id
            GROUP BY documents.id
            ORDER BY documents.id"""
        ).fetchall()
        return [
            ImportedDocument(
                id=row["id"],
                name=row["display_name"],
                page_count=row["page_count"],
                chunk_count=row["chunk_count"],
            )
            for row in rows
        ]

    @_locked
    def collection_health(self, source_attention: tuple[SourceAttention, ...]) -> CollectionHealth:
        row = self._connection.execute(
            """SELECT COUNT(DISTINCT documents.id) AS document_count,
            COUNT(DISTINCT pages.id) AS page_count,
            COUNT(chunks.id) AS chunk_count
            FROM documents
            LEFT JOIN pages ON pages.document_id = documents.id
            LEFT JOIN chunks ON chunks.page_id = pages.id"""
        ).fetchone()
        return CollectionHealth(
            document_count=row["document_count"],
            page_count=row["page_count"],
            chunk_count=row["chunk_count"],
            unavailable_source_count=sum(item.status == "source unavailable" for item in source_attention),
            changed_source_count=sum(item.status == "source changed since import" for item in source_attention),
            baseline_reindex_count=sum(item.status == "source needs baseline reindex" for item in source_attention),
            stale_chunking_count=sum(item.status == "chunking outdated" for item in source_attention),
            source_attention=source_attention,
        )

    @_locked
    def stale_chunking_document_ids(self) -> set[int]:
        """Documents whose stored chunks predate the current chunker (ADR-0018)."""
        rows = self._connection.execute(
            "SELECT id FROM documents WHERE chunking_version IS NULL OR chunking_version != ?",
            (CHUNKING_VERSION,),
        ).fetchall()
        return {row["id"] for row in rows}

    @_locked
    def source_records(self) -> list[tuple[int, str, Path, str | None, int | None, int | None]]:
        rows = self._connection.execute(
            """SELECT id, display_name, canonical_path, source_fingerprint, source_size, source_mtime_ns
            FROM documents ORDER BY id"""
        ).fetchall()
        return [
            (
                row["id"],
                row["display_name"],
                Path(row["canonical_path"]),
                row["source_fingerprint"],
                row["source_size"],
                row["source_mtime_ns"],
            )
            for row in rows
        ]

    @_locked
    def source_path(self, document_id: int) -> Path | None:
        row = self._connection.execute(
            "SELECT canonical_path FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        return Path(row["canonical_path"]) if row is not None else None

    @_locked
    def inspect_document(self, document_id: int) -> DocumentInspection | None:
        document_row = self._connection.execute(
            """SELECT documents.id, documents.display_name, COUNT(DISTINCT pages.id) AS page_count,
            COUNT(chunks.id) AS chunk_count
            FROM documents
            LEFT JOIN pages ON pages.document_id = documents.id
            LEFT JOIN chunks ON chunks.page_id = pages.id
            WHERE documents.id = ?
            GROUP BY documents.id""",
            (document_id,),
        ).fetchone()
        if document_row is None:
            return None
        page_rows = self._connection.execute(
            """SELECT pages.id AS page_id, pages.page_number, pages.section, pages.extraction_method,
            pages.ocr_confidence, chunks.id AS chunk_id, chunks.char_start, chunks.char_end
            FROM pages
            LEFT JOIN chunks ON chunks.page_id = pages.id
            WHERE pages.document_id = ?
            ORDER BY pages.page_number, chunks.id""",
            (document_id,),
        ).fetchall()
        pages: list[PageInspection] = []
        for row in page_rows:
            if not pages or pages[-1].page_number != row["page_number"]:
                pages.append(
                    PageInspection(
                        page_number=row["page_number"],
                        section=row["section"],
                        extraction_method=row["extraction_method"],
                        ocr_confidence=row["ocr_confidence"],
                        chunks=(),
                    )
                )
            if row["chunk_id"] is not None:
                page = pages[-1]
                pages[-1] = PageInspection(
                    page_number=page.page_number,
                    section=page.section,
                    extraction_method=page.extraction_method,
                    ocr_confidence=page.ocr_confidence,
                    chunks=page.chunks + (
                        ChunkInspection(
                            id=row["chunk_id"],
                            char_start=row["char_start"],
                            char_end=row["char_end"],
                        ),
                    ),
                )
        return DocumentInspection(
            document=ImportedDocument(
                id=document_row["id"],
                name=document_row["display_name"],
                page_count=document_row["page_count"],
                chunk_count=document_row["chunk_count"],
            ),
            pages=tuple(pages),
        )

    @_locked
    def list_chunks(self, chunk_ids: list[int] | None = None) -> list[Chunk]:
        if chunk_ids == []:
            return []
        where = f"WHERE chunks.id IN ({','.join('?' for _ in chunk_ids)})" if chunk_ids is not None else ""
        rows = self._connection.execute(
            f"""SELECT chunks.id, documents.id AS document_id, documents.display_name, pages.page_number,
            pages.section, chunks.text, chunks.char_start, chunks.char_end, pages.extraction_method,
            pages.ocr_confidence
            FROM chunks
            JOIN pages ON pages.id = chunks.page_id
            JOIN documents ON documents.id = pages.document_id
            {where}
            ORDER BY chunks.id""",
            chunk_ids or (),
        ).fetchall()
        return [
            Chunk(
                id=row["id"], document_id=row["document_id"], document_name=row["display_name"],
                page_number=row["page_number"], section=row["section"], text=row["text"],
                char_start=row["char_start"], char_end=row["char_end"], extraction_method=row["extraction_method"],
                ocr_confidence=row["ocr_confidence"],
            )
            for row in rows
        ]

    @_locked
    def keyword_search(self, terms: set[str], limit: int = 20, document_ids: set[int] | None = None) -> list[int]:
        """Chunk IDs ranked by BM25 over any of the terms, best first, optionally only from the given documents."""
        if not terms or limit < 1 or document_ids == set():
            return []
        # Terms are letters and digits only, so quoting each one keeps FTS5 query syntax out of the question.
        query = " OR ".join(f'"{term}"' for term in sorted(terms))
        if document_ids is None:
            rows = self._connection.execute(
                "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank, rowid LIMIT ?", (query, limit)
            ).fetchall()
        else:
            # Filtering before the limit keeps a large collection outside the scope from crowding out the documents in it.
            placeholders = ",".join("?" * len(document_ids))
            rows = self._connection.execute(
                f"""SELECT chunks_fts.rowid FROM chunks_fts JOIN chunks ON chunks.id = chunks_fts.rowid
                JOIN pages ON pages.id = chunks.page_id
                WHERE chunks_fts MATCH ? AND pages.document_id IN ({placeholders})
                ORDER BY chunks_fts.rank, chunks_fts.rowid LIMIT ?""",
                (query, *sorted(document_ids), limit),
            ).fetchall()
        return [row[0] for row in rows]

    def _create_schema(self) -> None:
        keyword_index_exists = self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'chunks_fts'"
        ).fetchone() is not None
        created = self._connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'documents'").fetchone() is None
        migrated = False
        with self._connection:
            self._connection.executescript(
                """CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY,
                    canonical_path TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    source_fingerprint TEXT,
                    source_size INTEGER,
                    source_mtime_ns INTEGER
                );
                CREATE TABLE IF NOT EXISTS pages (
                    id INTEGER PRIMARY KEY,
                    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL CHECK(page_number > 0),
                    section TEXT,
                    extraction_method TEXT NOT NULL,
                    ocr_confidence REAL,
                    UNIQUE(document_id, page_number)
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY,
                    page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
                    text TEXT NOT NULL CHECK(length(text) > 0),
                    char_start INTEGER NOT NULL CHECK(char_start >= 0),
                    char_end INTEGER NOT NULL CHECK(char_end > char_start)
                );
                CREATE INDEX IF NOT EXISTS chunks_page_id_idx ON chunks(page_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    text, content='chunks', content_rowid='id', tokenize='porter unicode61'
                );
                CREATE TRIGGER IF NOT EXISTS chunks_fts_insert AFTER INSERT ON chunks BEGIN
                    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
                END;
                CREATE TRIGGER IF NOT EXISTS chunks_fts_delete AFTER DELETE ON chunks BEGIN
                    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
                END;"""
            )
            if not keyword_index_exists:  # Collections imported before the keyword index existed.
                self._connection.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('rebuild')")
                migrated = True
            document_columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(documents)")}
            for column, definition in (
                ("source_fingerprint", "TEXT"),
                ("source_size", "INTEGER"),
                ("source_mtime_ns", "INTEGER"),
                ("chunking_version", "TEXT"),
            ):
                if column not in document_columns:
                    self._connection.execute(f"ALTER TABLE documents ADD COLUMN {column} {definition}")
                    migrated = True
            if created or migrated:
                self._connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
