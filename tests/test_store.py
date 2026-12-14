from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hearth.service import HearthService
from hearth.store import SCHEMA_VERSION, NewerDatabaseError, SQLiteStore, current_database_problem


class SQLiteStoreMigrationTests(unittest.TestCase):
    def test_legacy_document_schema_adds_source_freshness_columns(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        database = Path(temporary_directory.name) / "hearth.sqlite"
        source = Path(temporary_directory.name) / "legacy.md"
        source.write_text("Legacy source.", encoding="utf-8")
        connection = sqlite3.connect(database)
        connection.execute(
            """CREATE TABLE documents (
            id INTEGER PRIMARY KEY,
            canonical_path TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO documents (canonical_path, display_name) VALUES (?, ?)", (str(source.resolve()), source.name)
        )
        connection.commit()
        connection.close()

        store = SQLiteStore(database)
        columns = {row["name"] for row in store._connection.execute("PRAGMA table_info(documents)")}
        record = store.source_records()[0]
        store.close()

        service = HearthService(database)
        self.addCleanup(service.close)
        health = service.collection_health()

        self.assertTrue({"source_fingerprint", "source_size", "source_mtime_ns"}.issubset(columns))
        self.assertEqual(record[3:], (None, None, None))
        self.assertEqual(health.baseline_reindex_count, 1)
        self.assertEqual(health.source_attention[0].status, "source needs baseline reindex")

        service.import_document(str(source))

        self.assertEqual(service.collection_health().baseline_reindex_count, 0)


class KeywordIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.directory = Path(temporary_directory.name)
        self.database = self.directory / "hearth.sqlite"
        self.decision = self.directory / "decision.md"
        self.decision.write_text("ADR-0024 keeps outbound data per destination.", encoding="utf-8")
        (self.directory / "other.md").write_text("The garden needs water on Tuesdays.", encoding="utf-8")

    def test_an_exact_identifier_is_found_and_forgotten_when_its_document_is_removed(self) -> None:
        service = HearthService(self.database)
        self.addCleanup(service.close)
        service.import_document(str(self.decision))
        service.import_document(str(self.directory / "other.md"))

        answer = service.answer("What does ADR-0024 decide?")

        self.assertEqual((answer.status, answer.citations[0].document_name), ("supported", "decision.md"))
        service.remove_document(str(self.decision))
        self.assertEqual(service.answer("What does ADR-0024 decide?").status, "abstained")

    def test_search_report_orders_candidates_by_bm25(self) -> None:
        service = HearthService(self.database)
        self.addCleanup(service.close)
        service.import_document(str(self.directory / "other.md"))
        stronger = self.directory / "garden.txt"
        stronger.write_text("Garden garden garden.", encoding="utf-8")
        service.import_document(str(stronger))

        report = service.search_report("garden")

        self.assertEqual(report["retrieval"], {"mode": "keyword"})
        self.assertEqual([item["document"] for item in report["candidates"]], ["garden.txt", "other.md"])
        self.assertEqual([item["document"] for item in report["evidence"]], ["garden.txt", "other.md"])

    def test_porter_match_is_listed_but_not_cited_when_the_lexical_gate_abstains(self) -> None:
        service = HearthService(self.database)
        self.addCleanup(service.close)
        service.import_document(str(self.directory / "other.md"))

        report = service.search_report("gardens")

        self.assertEqual((report["status"], report["evidence"], report["gate"]["passed"]), ("abstained", [], False))
        self.assertEqual([(item["document"], item["cited"]) for item in report["candidates"]], [("other.md", False)])
        self.assertNotIn("Tuesdays", json.dumps(report))

    def scoped_collection(self) -> tuple[HearthService, Path]:
        inside, outside = self.directory / "notes", self.directory / "elsewhere"
        inside.mkdir(); outside.mkdir()
        service = HearthService(self.database)
        self.addCleanup(service.close)
        (inside / "garden.md").write_text("The garden owner is Ada.", encoding="utf-8")
        service.import_document(str(inside / "garden.md"))
        for number in range(25):  # Better matches outside the scope, more than a page of candidates.
            (outside / f"owner-{number}.md").write_text(f"The garden owner owner owner is person {number}.", encoding="utf-8")
            service.import_document(str(outside / f"owner-{number}.md"))
        return service, inside

    def test_recall_within_a_folder_returns_only_its_documents_even_when_outside_matches_are_better(self) -> None:
        service, inside = self.scoped_collection()

        report = service.search_report("Who is the garden owner?", within=(inside,))
        everything = service.search_report("Who is the garden owner?")

        self.assertEqual({item["document"] for item in report["evidence"] + report["candidates"]}, {"garden.md"})
        self.assertEqual(report["scope"], {"recall_roots": ["notes"]})
        self.assertEqual({item["location"] for item in report["evidence"] + report["candidates"]}, {"notes/garden.md"})
        self.assertNotIn(str(self.directory), json.dumps(report))
        self.assertNotIn("garden.md", [item["document"] for item in everything["candidates"]])

    def test_scope_excludes_siblings_and_symlinks_targeting_other_folders(self) -> None:
        inside, outside = self.directory / "notes", self.directory / "private"
        inside.mkdir(); outside.mkdir()
        (inside / "garden.md").write_text("The garden owner is Ada.", encoding="utf-8")
        (outside / "secret-plan.md").write_text("The garden owner question: the garden owner is secretly Lin.", encoding="utf-8")
        (inside / "linked-plan.md").symlink_to(outside / "secret-plan.md")
        sibling = self.directory / "notes-archive"
        sibling.mkdir()
        (sibling / "old.md").write_text("The garden owner was Ada's neighbour.", encoding="utf-8")
        service = HearthService(self.database)
        self.addCleanup(service.close)
        for path in (inside / "garden.md", outside / "secret-plan.md", inside / "linked-plan.md", sibling / "old.md"):
            service.import_document(str(path))

        report = service.search_report("Who is the garden owner?", within=(inside,))
        _, record = service.trace("Who is the garden owner?", within=(inside,))
        self.assertEqual(len(record["keyword"]), 1)
        self.assertEqual(record["keyword"], record["citations"])
        self.assertEqual({item["document"] for item in report["evidence"] + report["candidates"]}, {"garden.md"})
        self.assertNotIn("Lin", json.dumps(report))

    def test_no_recall_roots_retrieves_nothing(self) -> None:
        service = HearthService(self.database)
        self.addCleanup(service.close)
        service.import_document(str(self.decision))

        report = service.search_report("What does ADR-0024 decide?", within=())

        self.assertEqual((report["status"], report["evidence"], report["candidates"]), ("abstained", [], []))

    def test_a_collection_imported_before_the_keyword_index_is_backfilled(self) -> None:
        service = HearthService(self.database)
        service.import_document(str(self.decision))
        service.close()
        connection = sqlite3.connect(self.database)
        connection.executescript(
            "DROP TRIGGER chunks_fts_insert; DROP TRIGGER chunks_fts_delete; DROP TABLE chunks_fts;"
        )
        connection.close()

        store = SQLiteStore(self.database)
        self.addCleanup(store.close)

        self.assertEqual(len(store.keyword_search({"0024"})), 1)


if __name__ == "__main__":
    unittest.main()


class SchemaVersionTests(unittest.TestCase):
    """ADR-0038: a database a newer Hearth migrated is refused; opening an unmigrated current one leaves it byte for byte."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.path = Path(self.temporary_directory.name) / "hearth.sqlite"

    def version(self) -> int:
        connection = sqlite3.connect(self.path)
        try:
            return connection.execute("PRAGMA user_version").fetchone()[0]
        finally:
            connection.close()

    def test_a_new_database_is_stamped(self) -> None:
        SQLiteStore(self.path).close()

        self.assertEqual(self.version(), SCHEMA_VERSION)

    def test_a_current_unstamped_database_opens_unchanged(self) -> None:
        SQLiteStore(self.path).close()
        sqlite3.connect(self.path).execute("PRAGMA user_version = 0").connection.close()  # As databases made before versions were.
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()

        SQLiteStore(self.path).close()

        self.assertEqual((self.version(), hashlib.sha256(self.path.read_bytes()).hexdigest()), (0, before))

    def test_an_older_database_is_migrated_and_stamped(self) -> None:
        connection = sqlite3.connect(self.path)
        connection.executescript("CREATE TABLE documents (id INTEGER PRIMARY KEY, canonical_path TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL);")
        connection.close()

        SQLiteStore(self.path).close()

        self.assertEqual(self.version(), SCHEMA_VERSION)

    def test_a_database_a_newer_hearth_migrated_is_refused_and_left_as_it_is(self) -> None:
        SQLiteStore(self.path).close()
        sqlite3.connect(self.path).execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}").connection.close()
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()

        with self.assertRaisesRegex(NewerDatabaseError, "newer Hearth"):
            SQLiteStore(self.path)

        self.assertIn("newer Hearth", current_database_problem(self.path))
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)
