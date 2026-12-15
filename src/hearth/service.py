from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .answering import answer_from_evidence
from .chunking import chunk_page
from .domain import (
    Answer,
    Chunk,
    CollectionHealth,
    DocumentInspection,
    Evidence,
    ExtractedPage,
    ImportedDocument,
    ImportError,
    ImportSummary,
    SourceAttention,
    SourceDocument,
)
from .store import SQLiteStore


KEYWORD_CANDIDATES = 20
CITATIONS = 6
STOP_WORDS = frozenset({
    "a", "an", "and", "are", "at", "be", "for", "from", "in", "is", "it", "of", "on",
    "or", "the", "to", "was", "what", "where", "who", "with",
})


class HearthService:
    def __init__(self, database_path: Path):
        self._store = SQLiteStore(database_path)

    def close(self) -> None:
        self._store.close()

    def import_document(self, raw_path: str) -> int:
        path = _validated_local_file(raw_path)
        source_state = _source_state(path)
        document = _extract_note(path)
        if _source_state(path) != source_state:
            raise ImportError("The source file changed during import. Retry after it finishes changing.")
        chunks_by_page = {page.page_number: chunk_page(page) for page in document.pages}
        if not any(chunks_by_page.values()):
            raise ImportError("No extractable text was found in the document.")
        return self._store.replace_document(path, document.pages, chunks_by_page, *source_state)

    def import_with_summary(self, raw_path: str) -> ImportSummary:
        return self._import_summary(self.import_document(raw_path))

    def remove_document(self, raw_path: str) -> bool:
        return self._store.remove_document(_validated_local_path(raw_path))

    def index_note(self, path: Path, root: Path) -> bool:
        """Index one Markdown note under `root`, or drop its record when the note is blank; True when it is indexed.

        Used by workbench/notes.py, which saves blank notes too, so blank is not an error here as it is for import.
        """
        path = _note_path(path, root)
        try:
            blank = not path.read_text(encoding="utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ImportError("Notes must be UTF-8 encoded.") from exc
        except OSError as exc:
            raise ImportError("The note could not be read.") from exc
        if blank:
            self._store.remove_document(path)
            return False
        self.import_document(str(path))
        return True

    def remove_note(self, path: Path, root: Path) -> bool:
        """Drop one note's record, leaving every record outside `root` alone."""
        return self._store.remove_document(_note_path(path, root))

    def note_records(self, root: Path) -> dict[Path, tuple[int, int | None, int | None]]:
        """Each indexed document under `root`: its id, and the size and mtime it was indexed at."""
        root = root.expanduser().resolve()
        return {path: (document_id, size, mtime_ns) for document_id, _, path, _, size, mtime_ns in self._store.source_records()
                if path.is_relative_to(root)}

    def note_chunks(self, question: str, paths: dict[int, Path], limit: int) -> list[tuple[Path, Chunk]]:
        """Chunks ranked by BM25 from the given documents only (id to path), each with its document's path.

        An empty `paths` finds nothing, so a caller can never widen the search to the whole collection by accident.
        """
        chunk_ids = self._store.keyword_search(terms(question), limit=limit, document_ids=set(paths))
        chunks = {chunk.id: chunk for chunk in self._store.list_chunks(chunk_ids)}
        return [(paths[chunks[i].document_id], chunks[i]) for i in chunk_ids if i in chunks]

    def plan_remove_document(self, document_id: int) -> ImportedDocument:
        """Confirm one record exists before an explicit local-record removal."""
        inspection = self.inspect_document(document_id)
        if inspection is None:
            raise ImportError(f"No imported document with ID {document_id}.")
        return inspection.document

    def remove_document_by_id(self, document_id: int) -> bool:
        """Remove one collection record by ID without deleting its source file."""
        self.plan_remove_document(document_id)
        return self._store.remove_document_by_id(document_id)

    def reindex_document(self, raw_path: str) -> int:
        """Re-extract and replace all derived chunks for one local document."""
        return self.import_document(raw_path)

    def reindex_with_summary(self, raw_path: str) -> ImportSummary:
        return self._import_summary(self.reindex_document(raw_path))

    def plan_reindex_document(self, document_id: int) -> ImportedDocument:
        """Confirm the current source is available before an explicit reindex."""
        inspection = self.inspect_document(document_id)
        source_path = self._store.source_path(document_id)
        if inspection is None or source_path is None:
            raise ImportError(f"No imported document with ID {document_id}.")
        _validated_local_file(str(source_path))
        return inspection.document

    def reindex_document_by_id(self, document_id: int) -> ImportSummary:
        """Reindex a selected record while keeping its private path inside the service boundary."""
        self.plan_reindex_document(document_id)
        source_path = self._store.source_path(document_id)
        assert source_path is not None
        return self.reindex_with_summary(str(source_path))

    def list_documents(self) -> list[ImportedDocument]:
        """Return collection metadata without document text or canonical source paths."""
        return self._store.list_documents()

    def inspect_document(self, document_id: int) -> DocumentInspection | None:
        """Return one document's page and chunk provenance without document text."""
        return self._store.inspect_document(document_id)

    def collection_health(self) -> CollectionHealth:
        attention = []
        stale_chunking = self._store.stale_chunking_document_ids()
        for document_id, document_name, source_path, fingerprint, source_size, source_mtime_ns in self._store.source_records():
            status = _source_attention_status(source_path, fingerprint, source_size, source_mtime_ns)
            if status is None and document_id in stale_chunking:
                status = "chunking outdated"
            if status is not None:
                attention.append(SourceAttention(document_id, document_name, status))
        return self._store.collection_health(tuple(attention))

    def answer(self, question: str) -> Answer:
        """Answer from cited evidence or abstain."""
        return self._search(question)[0]

    def trace(self, question: str, *, within: tuple[Path, ...] | None = None) -> tuple[Answer, dict[str, object]]:
        """Return the answer and its ranked chunk IDs and lexical-support decision."""
        allowed = set(self._locations_within(within)) if within is not None else None
        answer, ranked, lexical_support = self._search(question, allowed)
        return answer, {
            "question": question,
            "within": [root.name or str(root) for root in within] if within is not None else None,
            "keyword": [chunk.id for chunk in ranked],
            "citations": [citation.chunk_id for citation in answer.citations],
            "lexical_support": lexical_support,
            "status": answer.status,
        }

    def _search(
        self, question: str, document_ids: set[int] | None = None
    ) -> tuple[Answer, list[Chunk], bool | None]:
        chunk_ids = self._store.keyword_search(terms(question), limit=KEYWORD_CANDIDATES, document_ids=document_ids)
        chunks = {chunk.id: chunk for chunk in self._store.list_chunks(chunk_ids)}
        ranked = [chunks[chunk_id] for chunk_id in chunk_ids if chunk_id in chunks]
        answer = answer_from_evidence([Evidence(chunk=chunk, score=0.0) for chunk in ranked[:CITATIONS]])
        if not answer.citations:
            return answer, ranked, None
        lexical_support = has_lexical_support(question, [citation.quote for citation in answer.citations])
        return (answer if lexical_support else Answer.abstain()), ranked, lexical_support

    def _locations_within(self, roots: tuple[Path, ...]) -> dict[int, str]:
        """Each in-scope document's path relative to its recall root, prefixed with the root's name."""
        resolved = [root.expanduser().resolve() for root in roots]
        locations = {}
        for document_id, _, path, *_ in self._store.source_records():
            root = next((root for root in resolved if path.is_relative_to(root)), None)
            if root is not None:
                locations[document_id] = str(Path(root.name) / path.relative_to(root))
        return locations

    def search_report(
        self, question: str, *, within: tuple[Path, ...] | None = None
    ) -> dict[str, object]:
        """The answer as data for agents: accepted evidence with provenance, kept apart from unaccepted candidates.

        Evidence is what the current gate accepted and the answer cites; candidates are everything retrieval
        returned, without text. Passing the gate shows term overlap only, and the report says so.
        """
        location = self._locations_within(within) if within is not None else {}
        answer, ranked, lexical_support = self._search(question, set(location) if within is not None else None)
        chunks = {chunk.id: chunk for chunk in ranked}
        health = self.collection_health()
        freshness = {item.document_id: item.status for item in health.source_attention}
        cited = {citation.chunk_id for citation in answer.citations}
        scope = {"collection": "everything indexed"}
        if within is not None:
            scope = {"recall_roots": [root.name or str(root) for root in within]}
        return {
            "question": question,
            "status": answer.status,
            "scope": scope,
            "retrieval": {"mode": "keyword"},
            "gate": {
                "rule": "ADR-0009: a cited excerpt shares at least one non-stopword term with the question",
                "passed": lexical_support,
                "note": "Passing shows term overlap only. It does not show that the evidence answers the question.",
            },
            "evidence": [
                {"rank": rank, "chunk_id": citation.chunk_id, "document_id": chunks[citation.chunk_id].document_id,
                 "document": citation.document_name, "page": citation.page_number, "section": citation.section,
                 "char_start": chunks[citation.chunk_id].char_start, "char_end": chunks[citation.chunk_id].char_end,
                 "extraction": citation.extraction_method, "ocr_confidence": citation.ocr_confidence,
                 "source": freshness.get(chunks[citation.chunk_id].document_id, "current"),
                 **({"location": location[chunks[citation.chunk_id].document_id]} if location else {}),
                 "excerpt": citation.quote}
                for rank, citation in enumerate(answer.citations, start=1)
            ],
            "candidates": [
                {"rank": rank, "chunk_id": chunk.id, "document_id": chunk.document_id,
                 "document": chunk.document_name, "page": chunk.page_number,
                 "cited": chunk.id in cited, "source": freshness.get(chunk.document_id, "current"),
                 **({"location": location[chunk.document_id]} if location else {})}
                for rank, chunk in enumerate(ranked, start=1)
            ],
        }

    def _import_summary(self, document_id: int) -> ImportSummary:
        inspection = self.inspect_document(document_id)
        if inspection is None:
            raise RuntimeError("Imported document could not be inspected.")
        return ImportSummary(document=inspection.document)


def _extract_note(path: Path) -> SourceDocument:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ImportError("Notes must be UTF-8 encoded.") from exc
    except OSError as exc:
        raise ImportError("The local source file could not be read for import.") from exc
    if not text.strip():
        raise ImportError("Cannot import an empty note.")
    return SourceDocument(path=path, pages=(ExtractedPage(1, text, _first_markdown_heading(text)),))


def _first_markdown_heading(text: str) -> str | None:
    for line in text.splitlines():
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            if heading:
                return heading
    return None


def terms(text: str) -> set[str]:
    return {
        term.lower()
        for term in re.findall(r"[A-Za-z0-9]+", text)
        if len(term) > 1 and term.lower() not in STOP_WORDS
    }


def has_lexical_support(question: str, texts: list[str]) -> bool:
    """Returns whether cited text contains a meaningful term from the question."""
    question_terms = terms(question)
    if not question_terms:
        return False
    return any(question_terms.intersection(terms(text)) for text in texts)


def _validated_local_file(raw_path: str) -> Path:
    path = _validated_local_path(raw_path)
    if not path.is_file():
        raise ImportError("Import path must be a regular file.")
    if path.suffix.lower() not in {".md", ".markdown", ".txt"}:
        raise ImportError(f"Unsupported note type: {path.suffix or 'no extension'}")
    return path


def _validated_local_path(raw_path: str) -> Path:
    if not raw_path or "\x00" in raw_path:
        raise ImportError("A valid local file path is required.")
    try:
        return Path(raw_path).expanduser().resolve(strict=False)
    except OSError as exc:
        raise ImportError("A valid local file path is required.") from exc


def _note_path(path: Path, root: Path) -> Path:
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(root.expanduser().resolve()) or resolved.suffix != ".md":
        raise ImportError("Only Markdown notes inside the notes folder can be indexed here.")
    return resolved


def _source_state(path: Path) -> tuple[str, int, int]:
    try:
        metadata = path.stat()
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while block := source.read(1024 * 1024):
                digest.update(block)
    except OSError as exc:
        raise ImportError("The local source file could not be read for import.") from exc
    return digest.hexdigest(), metadata.st_size, metadata.st_mtime_ns


def _source_attention_status(
    path: Path, fingerprint: str | None, source_size: int | None, source_mtime_ns: int | None
) -> str | None:
    if not path.is_file():
        return "source unavailable"
    if fingerprint is None or source_size is None or source_mtime_ns is None:
        return "source needs baseline reindex"
    try:
        metadata = path.stat()
    except OSError:
        return "source unavailable"
    if metadata.st_size == source_size and metadata.st_mtime_ns == source_mtime_ns:
        return None
    try:
        current_fingerprint, _, _ = _source_state(path)
    except ImportError:
        return "source unavailable"
    return None if current_fingerprint == fingerprint else "source changed since import"
