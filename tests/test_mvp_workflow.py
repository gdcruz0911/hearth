from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hearth.service import HearthService


class MvpWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        root = Path(temporary_directory.name)
        self.note = root / "operations.md"
        self.note.write_text("# Operations\n\nThe archive location is local encrypted storage.\n", encoding="utf-8")
        self.service = HearthService(root / "hearth.sqlite")
        self.addCleanup(self.service.close)

    def test_personal_collection_workflow_imports_checks_searches_reindexes_and_removes(self) -> None:
        imported = self.service.import_with_summary(str(self.note)).document
        health = self.service.collection_health()
        report = self.service.search_report("Where is the archive location?")
        inspection = self.service.inspect_document(imported.id)

        self.assertEqual((imported.page_count, imported.chunk_count), (1, 1))
        self.assertEqual((health.document_count, health.unavailable_source_count), (1, 0))
        self.assertEqual(inspection.document, imported)
        self.assertEqual(report["status"], "supported")
        evidence, = report["evidence"]
        self.assertEqual((evidence["document"], evidence["page"], evidence["section"]), ("operations.md", 1, "Operations"))
        self.assertIn("The archive location is local encrypted storage.", evidence["excerpt"])

        self.note.write_text("# Operations\n\nThe archive location is the south vault.\n", encoding="utf-8")
        reindexed = self.service.reindex_document_by_id(imported.id).document
        updated = self.service.answer("Where is the archive location?")

        self.assertIn("The archive location is the south vault.", updated.text)
        self.assertTrue(self.service.remove_document_by_id(reindexed.id))
        self.assertTrue(self.note.is_file())
        self.assertEqual(self.service.collection_health().document_count, 0)
        self.assertEqual(self.service.answer("Where is the archive location?").status, "abstained")

    def test_health_flags_source_change_until_explicit_reindex(self) -> None:
        self.service.import_document(str(self.note))
        self.note.write_text("# Operations\n\nThe deployment owner is Lin.\n", encoding="utf-8")

        health = self.service.collection_health()

        self.assertEqual(health.changed_source_count, 1)
        self.assertEqual(health.source_attention[0].status, "source changed since import")
        self.assertEqual(self.service.answer("Who is the deployment owner?").status, "abstained")

        self.service.reindex_document(str(self.note))

        refreshed = self.service.collection_health()
        self.assertEqual(refreshed.changed_source_count, 0)
        self.assertEqual(refreshed.source_attention, ())

    def test_remove_can_clear_an_unavailable_source_record(self) -> None:
        document_id = self.service.import_document(str(self.note))
        self.note.unlink()

        self.assertEqual(self.service.collection_health().unavailable_source_count, 1)
        self.assertTrue(self.service.remove_document_by_id(document_id))
        self.assertEqual(self.service.list_documents(), [])


if __name__ == "__main__":
    unittest.main()
