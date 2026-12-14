from __future__ import annotations

import sqlite3
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from hearth.domain import ImportError
from hearth.service import HearthService


class HearthServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.database = self.root / "hearth.sqlite"
        self.note = self.root / "facts.md"
        self.note.write_text("# Operations\n\nThe deployment owner is Ada.\n", encoding="utf-8")
        self.service = HearthService(self.database)

    def tearDown(self) -> None:
        self.service.close()
        self.temporary_directory.cleanup()

    def test_answer_cites_exact_note_page_and_section(self) -> None:
        self.service.import_document(str(self.note))

        answer = self.service.answer("Who is the deployment owner?")

        self.assertEqual(answer.status, "supported")
        self.assertEqual(answer.citations[0].document_name, "facts.md")
        self.assertEqual(answer.citations[0].page_number, 1)
        self.assertEqual(answer.citations[0].section, "Operations")
        self.assertIn("Ada", answer.citations[0].quote)

    def test_unsupported_question_abstains(self) -> None:
        self.service.import_document(str(self.note))

        answer = self.service.answer("What is the annual budget?")

        self.assertEqual(answer.status, "abstained")
        self.assertEqual(answer.citations, ())

    def test_removal_deletes_searchable_content(self) -> None:
        self.service.import_document(str(self.note))

        self.assertTrue(self.service.remove_document(str(self.note)))
        self.assertEqual(self.service.answer("Who is the deployment owner?").status, "abstained")

    def test_reindex_replaces_prior_indexed_content(self) -> None:
        self.service.reindex_document(str(self.note))
        self.note.write_text("# Operations\n\nThe deployment owner is Lin.\n", encoding="utf-8")

        self.service.import_document(str(self.note))
        answer = self.service.answer("Who is the deployment owner?")

        self.assertEqual(answer.status, "supported")
        self.assertIn("Lin", answer.text)
        self.assertNotIn("Ada", answer.text)

    def test_import_accepts_markdown_and_plain_text_extensions(self) -> None:
        for name, contents, section in (
            ("decisions.MARKDOWN", "# Decisions\n\nRecord the release owner.", "Decisions"),
            ("notes.txt", "Record the maintenance window.", None),
        ):
            with self.subTest(name=name):
                path = self.root / name
                path.write_text(contents, encoding="utf-8")
                document = self.service.import_with_summary(str(path)).document
                self.assertEqual((document.name, document.page_count), (name, 1))
                self.assertEqual(self.service.inspect_document(document.id).pages[0].section, section)

    def test_import_rejects_unsupported_empty_and_invalid_notes(self) -> None:
        for name, content, error in (
            ("legacy.pdf", b"legacy", "Unsupported note type"),
            ("empty.md", b"  \n", "empty note"),
            ("invalid.txt", b"\xff", "UTF-8"),
        ):
            with self.subTest(name=name):
                path = self.root / name
                path.write_bytes(content)
                with self.assertRaisesRegex(ImportError, error):
                    self.service.import_document(str(path))
        self.assertEqual(self.service.list_documents(), [])

    def test_import_fails_when_source_changes_during_extraction(self) -> None:
        read_text = Path.read_text

        def read_and_change(path: Path, **kwargs) -> str:
            text = read_text(path, **kwargs)
            path.write_text("New contents.", encoding="utf-8")
            return text

        with mock.patch.object(Path, "read_text", read_and_change):
            with self.assertRaisesRegex(ImportError, "changed during import"):
                self.service.import_document(str(self.note))
        self.assertEqual(self.service.list_documents(), [])

    def test_collection_inspection_returns_metadata_without_document_text_or_source_path(self) -> None:
        document_id = self.service.import_document(str(self.note))

        documents = self.service.list_documents()
        inspection = self.service.inspect_document(document_id)

        self.assertEqual(documents[0].id, document_id)
        self.assertEqual(documents[0].name, "facts.md")
        self.assertEqual(documents[0].page_count, 1)
        self.assertEqual(documents[0].chunk_count, 1)
        self.assertIsNotNone(inspection)
        assert inspection is not None
        self.assertEqual(inspection.pages[0].page_number, 1)
        self.assertEqual(inspection.pages[0].section, "Operations")
        self.assertEqual(inspection.pages[0].extraction_method, "native")
        self.assertEqual(len(inspection.pages[0].chunks), 1)
        self.assertFalse(hasattr(inspection, "text"))
        self.assertFalse(hasattr(inspection.pages[0].chunks[0], "text"))

class StaleChunkingAttentionTests(unittest.TestCase):
    """ADR-0018: a chunking change is reported per document, never silently applied."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.database = self.root / "hearth.sqlite"
        self.source = self.root / "note.md"
        self.source.write_text("# Title\n\nAlpha beta gamma. Delta epsilon.\n", encoding="utf-8")
        self.service = HearthService(self.database)
        self.service.import_document(str(self.source))

    def tearDown(self) -> None:
        self.service.close()
        self.temporary_directory.cleanup()

    def _mark_legacy(self) -> None:
        connection = sqlite3.connect(self.database)
        connection.execute("UPDATE documents SET chunking_version = NULL")
        connection.commit()
        connection.close()

    def test_fresh_import_is_not_stale(self):
        health = self.service.collection_health()
        self.assertEqual(health.stale_chunking_count, 0)
        self.assertEqual(health.source_attention, ())

    def test_legacy_document_is_reported_and_reindex_clears_it(self):
        self._mark_legacy()
        health = self.service.collection_health()
        self.assertEqual(health.stale_chunking_count, 1)
        self.assertEqual([item.status for item in health.source_attention], ["chunking outdated"])

        self.service.reindex_document(str(self.source))
        self.assertEqual(self.service.collection_health().stale_chunking_count, 0)

    def test_unavailable_source_outranks_stale_chunking(self):
        # A missing source cannot be reindexed, so that is the actionable status.
        self._mark_legacy()
        self.source.unlink()
        statuses = [item.status for item in self.service.collection_health().source_attention]
        self.assertEqual(statuses, ["source unavailable"])


if __name__ == "__main__":
    unittest.main()
