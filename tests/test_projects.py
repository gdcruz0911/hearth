from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hearth.workbench import projects


class ProjectSettingsTests(unittest.TestCase):
    """The settings drawer's projects: saved to <HEARTH_HOME>/projects.json whole, and removing one never touches its folder."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patcher = mock.patch.dict(os.environ, {"HEARTH_HOME": str(self.root / "hearth")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.file = self.root / "hearth/projects.json"
        self.plain = self.root / "notes"
        self.plain.mkdir()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def test_listing_with_no_file_is_empty_and_writes_nothing(self) -> None:
        self.assertEqual(projects.list_projects(), {})
        self.assertFalse(self.file.exists())

    def test_saves_git_and_non_git_folders_and_marks_which_is_git(self) -> None:
        projects.save_project("code", str(self.repo), ["codex", "claude"], "make test")
        listed = projects.save_project("notes", str(self.plain), ["antigravity"])

        self.assertEqual(listed["code"], {"path": str(self.repo.resolve()), "providers": ["claude", "codex"], "check": "make test", "is_git": True})
        self.assertEqual(listed["notes"], {"path": str(self.plain.resolve()), "providers": ["antigravity"], "is_git": False})
        self.assertNotIn("is_git", json.loads(self.file.read_text())["code"], "is_git is for display, never saved")

    def test_an_update_keeps_keys_the_drawer_does_not_edit_and_an_empty_check_clears_it(self) -> None:
        self.file.parent.mkdir()
        self.file.write_text(json.dumps({"code": {"path": "/old", "providers": ["claude"], "check": "x", "turn_check": "pytest", "pr": True}}))

        projects.save_project("code", f"{self.repo}/.", ["codex"], "  ")

        self.assertEqual(json.loads(self.file.read_text())["code"],
                         {"path": str(self.repo.resolve()), "providers": ["codex"], "turn_check": "pytest", "pr": True})

    def test_refuses_bad_names_folders_and_agents_and_leaves_the_file_alone(self) -> None:
        projects.save_project("code", str(self.repo), ["claude"])
        before = self.file.read_text()
        for args in (("", str(self.repo), ["claude"]), ("Bad Name", str(self.repo), ["claude"]), ("../x", str(self.repo), ["claude"]),
                     ("ok", "", ["claude"]), ("ok", str(self.root / "missing"), ["claude"]), ("ok", str(self.repo / ".git/HEAD"), ["claude"]),
                     ("ok", str(self.repo), []), ("ok", str(self.repo), ["gpt"]), ("ok", str(self.repo), "claude")):
            with self.subTest(args=args), self.assertRaises(projects.ProjectError) as caught:
                projects.save_project(*args)
            self.assertIn("Next:", str(caught.exception))
        self.assertEqual(self.file.read_text(), before)

    def test_a_failed_write_leaves_the_old_file_whole(self) -> None:
        projects.save_project("code", str(self.repo), ["claude"])
        before = self.file.read_text()
        with mock.patch.object(projects.os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            projects.save_project("notes", str(self.plain), ["claude"])
        self.assertEqual(self.file.read_text(), before)

    def test_delete_drops_only_the_entry_and_keeps_the_folder(self) -> None:
        projects.save_project("code", str(self.repo), ["claude"])
        projects.save_project("notes", str(self.plain), ["claude"])

        left = projects.delete_project("notes")

        self.assertEqual(list(left), ["code"])
        self.assertTrue(self.plain.is_dir())
        with self.assertRaises(projects.ProjectError):
            projects.delete_project("notes")


if __name__ == "__main__":
    unittest.main()
