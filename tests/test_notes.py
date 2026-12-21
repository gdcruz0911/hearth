import os
import tempfile
import threading
import unittest
from pathlib import Path

from hearth.service import HearthService
from hearth.workbench import notes
from hearth.workbench.notes import NotesError


class NotesTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Left unresolved on purpose: on macOS the temp folder sits behind the /var -> /private/var symlink.
        self.base = Path(temporary.name)
        self.root = self.base / "Hearth"
        self.root.mkdir()
        self.service = HearthService(self.base / "hearth.sqlite")
        self.addCleanup(self.service.close)

    def indexed(self) -> set[str]:
        root = self.root.resolve()
        return {path.relative_to(root).as_posix() for path in self.service.note_records(self.root)}

    def refused(self, call, status: int = 400) -> NotesError:
        with self.assertRaises(NotesError) as caught:
            call()
        self.assertEqual(caught.exception.status, status)
        return caught.exception

    # ---------- the path boundary ----------

    def test_paths_outside_the_note_folders_are_refused(self) -> None:
        for path in ("../escape.md", "notes/../../escape.md", "/etc/passwd.md", str(self.root / "notes/a.md"),
                     ".git/config.md", "notes/.hidden.md", ".secret.md", "archive/old.md", "skills/tool.md",
                     "notes/archive/old.md", "notes/idea.txt", "notes/idea", "elsewhere/idea.md", "notes/a\x00.md",
                     "notes\\a.md", "", "   ", None, 7):
            with self.subTest(path=path):
                self.refused(lambda: notes.save_note(self.service, self.root, path, "x"))
                self.refused(lambda: notes.read_note(self.root, path))
        self.assertEqual(list(self.base.glob("*.md")), [])

    def test_a_symlink_is_never_read_or_written_through_even_inside_the_root(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.md").write_text("# Secret\n", encoding="utf-8")
        (self.root / "notes").symlink_to(outside)
        (self.root / "daily").mkdir()
        (self.root / "daily" / "link.md").symlink_to(outside / "secret.md")
        (self.root / "projects").mkdir()
        (self.root / "projects" / "alias").symlink_to(self.root / "daily")

        for path in ("notes/secret.md", "notes/new.md", "daily/link.md", "projects/alias/x.md"):
            with self.subTest(path=path):
                self.refused(lambda: notes.save_note(self.service, self.root, path, "overwritten"))
                self.refused(lambda: notes.read_note(self.root, path))
        self.assertEqual((outside / "secret.md").read_text(encoding="utf-8"), "# Secret\n")
        self.assertEqual(notes.list_notes(self.service, self.root)["notes"], [])
        self.assertEqual(self.indexed(), set())

    # ---------- create, read, edit, rename, delete ----------

    def test_a_note_is_created_read_edited_and_indexed(self) -> None:
        saved = notes.save_note(self.service, self.root, "notes/garden.md", "# Garden\n\nPlant tomatoes in May.\n")

        self.assertTrue(saved["indexed"])
        self.assertEqual((saved["note"]["path"], saved["note"]["title"]), ("notes/garden.md", "Garden"))
        self.assertEqual(notes.read_note(self.root, "notes/garden.md")["note"]["content"], "# Garden\n\nPlant tomatoes in May.\n")
        self.assertEqual(notes.search_notes(self.service, self.root, "tomatoes")["hits"][0]["location"], "notes/garden.md")

        notes.save_note(self.service, self.root, "notes/garden.md", "# Garden\n\nPlant peppers instead.\n")
        self.assertEqual(notes.search_notes(self.service, self.root, "tomatoes")["hits"], [])
        self.assertEqual(notes.search_notes(self.service, self.root, "peppers")["hits"][0]["location"], "notes/garden.md")
        self.assertEqual([p.name for p in (self.root / "notes").iterdir()], ["garden.md"])  # no temp file left behind
        self.assertEqual((self.root / "notes/garden.md").stat().st_mode & 0o777, 0o644)
        os.chmod(self.root / "notes/garden.md", 0o600)
        notes.save_note(self.service, self.root, "notes/garden.md", "kept private")
        self.assertEqual((self.root / "notes/garden.md").stat().st_mode & 0o777, 0o600)

    def test_saving_a_blank_note_keeps_the_file_and_drops_its_index_row(self) -> None:
        notes.save_note(self.service, self.root, "daily/2026-12-15.md", "Standup moved to ten.")
        self.assertEqual(self.indexed(), {"daily/2026-12-15.md"})

        saved = notes.save_note(self.service, self.root, "daily/2026-12-15.md", "  \n")

        self.assertFalse(saved["indexed"])
        self.assertEqual(self.indexed(), set())
        self.assertEqual(notes.read_note(self.root, "daily/2026-12-15.md")["note"]["content"], "  \n")
        self.assertEqual(notes.search_notes(self.service, self.root, "standup")["hits"], [])

    def test_rename_moves_the_file_and_its_index_row_and_refuses_to_overwrite(self) -> None:
        notes.save_note(self.service, self.root, "notes/draft.md", "Quarterly roadmap.")
        notes.save_note(self.service, self.root, "reports/taken.md", "Already here.")

        self.assertEqual(self.refused(lambda: notes.rename_note(self.service, self.root, "notes/draft.md", "reports/taken.md"), 409).status, 409)
        self.refused(lambda: notes.rename_note(self.service, self.root, "notes/missing.md", "notes/other.md"), 404)
        self.refused(lambda: notes.rename_note(self.service, self.root, "notes/draft.md", "../draft.md"))
        moved = notes.rename_note(self.service, self.root, "notes/draft.md", "projects/hearth/roadmap.md")

        self.assertEqual(moved["note"]["path"], "projects/hearth/roadmap.md")
        self.assertFalse((self.root / "notes/draft.md").exists())
        self.assertEqual(self.indexed(), {"projects/hearth/roadmap.md", "reports/taken.md"})
        self.assertEqual(notes.read_note(self.root, "reports/taken.md")["note"]["content"], "Already here.")

    def test_delete_removes_the_file_and_its_index_row(self) -> None:
        notes.save_note(self.service, self.root, "README.md", "# Hearth\n\nRoot-level notes are allowed.")

        self.assertEqual(notes.delete_note(self.service, self.root, "README.md"), {"deleted": "README.md"})
        self.assertFalse((self.root / "README.md").exists())
        self.assertEqual(self.indexed(), set())
        self.refused(lambda: notes.delete_note(self.service, self.root, "README.md"), 404)
        self.refused(lambda: notes.read_note(self.root, "README.md"), 404)

    # ---------- listing and sync ----------

    def test_the_list_groups_notes_by_folder_and_shows_no_absolute_path(self) -> None:
        notes.save_note(self.service, self.root, "notes/idea.md", "# Big idea\n\ntext")
        notes.save_note(self.service, self.root, "README.md", "plain")
        (self.root / "skills").mkdir()
        (self.root / "skills" / "tool.md").write_text("skill", encoding="utf-8")
        (self.root / "notes" / "image.png").write_bytes(b"png")

        listing = notes.list_notes(self.service, self.root)

        self.assertEqual(listing["folders"], ["notes", "daily", "projects", "reports"])
        self.assertEqual([(n["path"], n["folder"], n["name"], n["title"]) for n in listing["notes"]],
                         [("README.md", "", "README.md", "README"), ("notes/idea.md", "notes", "idea.md", "Big idea")])
        self.assertEqual(listing["notes"][1]["size"], len("# Big idea\n\ntext"))
        self.assertNotIn(str(self.base), repr(listing))
        self.assertNotIn(str(self.base.resolve()), repr(listing))

    def test_sync_picks_up_external_edits_and_deletes_and_leaves_other_records_alone(self) -> None:
        desktop = self.base / "Desktop"
        desktop.mkdir()
        (desktop / "private.md").write_text("Private salary figures.", encoding="utf-8")
        self.service.import_document(str(desktop / "private.md"))
        (self.root / "skills").mkdir()
        (self.root / "skills" / "tool.md").write_text("Imported skill on purpose.", encoding="utf-8")
        self.service.import_document(str(self.root / "skills" / "tool.md"))
        (self.root / "notes").mkdir()
        edited, deleted, blanked = (self.root / "notes" / name for name in ("edited.md", "deleted.md", "blanked.md"))
        edited.write_text("first version", encoding="utf-8")
        deleted.write_text("about to vanish", encoding="utf-8")
        blanked.write_text("about to be emptied", encoding="utf-8")
        first = notes.sync_index(self.service, self.root)
        self.assertEqual(first["indexed"], ["notes/blanked.md", "notes/deleted.md", "notes/edited.md"])
        self.assertEqual(notes.sync_index(self.service, self.root), {"indexed": [], "removed": []})

        edited.write_text("second version, longer", encoding="utf-8")
        deleted.unlink()
        blanked.write_text("", encoding="utf-8")
        second = notes.sync_index(self.service, self.root)

        self.assertEqual(second, {"indexed": ["notes/edited.md"], "removed": ["notes/blanked.md", "notes/deleted.md"]})
        self.assertEqual(self.indexed(), {"notes/edited.md", "skills/tool.md"})
        self.assertEqual(len(self.service.list_documents()), 3)  # Desktop and skills records are untouched
        self.assertEqual(notes.search_notes(self.service, self.root, "longer")["hits"][0]["location"], "notes/edited.md")

    # ---------- search scope ----------

    def test_search_never_returns_a_record_from_outside_the_notes(self) -> None:
        for folder in ("Desktop", "Documents", "Downloads"):
            (self.base / folder).mkdir()
            (self.base / folder / "leak.md").write_text("The launch codeword is falcon.", encoding="utf-8")
            self.service.import_document(str(self.base / folder / "leak.md"))
        (self.root / "archive").mkdir()
        (self.root / "archive" / "old.md").write_text("falcon in the archive", encoding="utf-8")
        self.service.import_document(str(self.root / "archive" / "old.md"))
        notes.save_note(self.service, self.root, "notes/birds.md", "# Birds\n\n## Raptors\n\nA falcon nests on the tower.")

        hits = notes.search_notes(self.service, self.root, "falcon")["hits"]

        self.assertEqual([hit["location"] for hit in hits], ["notes/birds.md"])
        self.assertEqual((hits[0]["title"], hits[0]["source"]), ("Birds", "current"))
        self.assertIsInstance(hits[0]["chunk_id"], int)
        self.assertIn("falcon", hits[0]["excerpt"])
        self.assertEqual(notes.search_notes(self.service, self.root, "codeword")["hits"], [])

    def test_search_falls_back_to_names_and_titles_without_repeating_a_note(self) -> None:
        notes.save_note(self.service, self.root, "projects/the-plan.md", "# What next\n\nwords")
        notes.save_note(self.service, self.root, "notes/plan-b.md", "The plan, if the first fails.")
        notes.save_note(self.service, self.root, "notes/blank.md", "")

        hits = notes.search_notes(self.service, self.root, "plan")["hits"]

        self.assertEqual([hit["location"] for hit in hits], ["notes/plan-b.md", "projects/the-plan.md"])
        self.assertEqual((hits[1]["chunk_id"], hits[1]["section"]), (None, None))
        self.assertEqual([h["location"] for h in notes.search_notes(self.service, self.root, "blank")["hits"]], ["notes/blank.md"])
        self.assertEqual(notes.search_notes(self.service, self.root, "the")["hits"][0]["location"], "projects/the-plan.md")
        self.assertEqual(notes.search_notes(self.service, self.root, "  ")["hits"], [])
        self.assertEqual(len(notes.search_notes(self.service, self.root, "plan", limit=1)["hits"]), 1)

    def test_replacing_indexed_note_with_external_symlink_prunes_record(self) -> None:
        outside = self.base / "outside.md"
        outside.write_text("# Outside\n\nSecret external body.\n", encoding="utf-8")
        notes.save_note(self.service, self.root, "notes/linkable.md", "# Linkable\n\nUnique token quasar.\n")
        target = self.root / "notes" / "linkable.md"
        target.unlink()
        target.symlink_to(outside)

        listed = notes.list_notes(self.service, self.root)
        searched = notes.search_notes(self.service, self.root, "quasar")

        self.assertEqual(listed["notes"], [])
        self.assertEqual(searched["hits"], [])

    def test_save_refuses_overwriting_external_edit_when_digest_is_stale(self) -> None:
        first = notes.save_note(self.service, self.root, "notes/conflict.md", "# V1\n")["note"]
        (self.root / "notes" / "conflict.md").write_text("# External edit\n", encoding="utf-8")

        with self.assertRaises(notes.NotesError) as raised:
            notes.save_note(self.service, self.root, "notes/conflict.md", "# Stale save\n", expected_sha256=first["sha256"])

        self.assertEqual(raised.exception.status, 409)
        self.assertEqual((self.root / "notes" / "conflict.md").read_text(encoding="utf-8"), "# External edit\n")


class StoreLockTests(unittest.TestCase):
    def test_threads_share_one_store_without_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "Hearth"
            service = HearthService(Path(temporary) / "hearth.sqlite")
            self.addCleanup(service.close)
            failures = []

            def work(number: int) -> None:
                try:
                    for turn in range(10):
                        notes.save_note(service, root, f"notes/n{number}.md", f"thread {number} turn {turn} words")
                        notes.search_notes(service, root, "words")
                except Exception as error:  # noqa: BLE001 - any failure is what the test reports
                    failures.append(error)

            threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual(failures, [])
            self.assertEqual(len(notes.list_notes(service, root)["notes"]), 4)
            self.assertEqual(service._store._connection.execute("PRAGMA busy_timeout").fetchone()[0], 5000)


if __name__ == "__main__":
    unittest.main()
