from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hearth import tools

BARE = "/usr/bin:/bin:/usr/sbin:/sbin"  # What an app opened from Finder starts with.


class ToolDiscoveryTests(unittest.TestCase):
    """ADR-0038: the app finds the person's tools without the login shell's PATH, and says plainly what is missing."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.first, self.second = self.root / "local-bin", self.root / "homebrew-bin"
        self.first.mkdir()
        self.second.mkdir()
        for patch in (mock.patch.object(tools, "TOOL_DIRS", (str(self.first), str(self.root / "absent"), str(self.second))),
                      mock.patch.dict(os.environ, {"PATH": BARE})):  # So no test here can reach the person's real agents.
            patch.start()
            self.addCleanup(patch.stop)

    def tool(self, folder: Path, name: str, version: str) -> None:
        script = folder / name
        script.write_text(f"#!/bin/sh\necho '{version}'\n", encoding="utf-8")
        script.chmod(0o755)

    def test_the_tool_folders_go_first_in_order_and_only_when_they_exist_and_are_missing(self) -> None:
        self.assertEqual(tools.with_tool_dirs(BARE), f"{self.first}:{self.second}:{BARE}")
        self.assertEqual(tools.with_tool_dirs(f"{self.second}:{BARE}"), f"{self.first}:{self.second}:{BARE}")
        self.assertEqual(tools.with_tool_dirs(""), f"{self.first}:{self.second}")

    def test_tools_in_those_folders_are_found_from_a_bare_path_with_their_versions(self) -> None:
        self.tool(self.first, "claude", "2.1.0 (Claude Code)")
        self.tool(self.second, "git", "git version 9.9")  # Ahead of /usr/bin/git, as in a terminal.

        report = tools.report()

        found = {tool["name"]: tool for tool in report["tools"]}
        self.assertEqual(set(found), {"git", "claude", "codex", "agy", "gh"})
        self.assertTrue(report["ready"])
        self.assertEqual((found["claude"]["path"], found["claude"]["version"]), (str(self.first / "claude"), "2.1.0 (Claude Code)"))
        self.assertEqual(found["git"]["path"], str(self.second / "git"))
        self.assertEqual(os.environ["PATH"], BARE)

    def test_without_an_implementing_agent_the_report_is_not_ready(self) -> None:
        self.tool(self.second, "git", "git version 9.9")

        report = tools.report()

        found = {tool["name"]: tool for tool in report["tools"]}
        self.assertFalse(report["ready"])
        self.assertIsNone(found["claude"]["path"])
        self.assertIsNone(found["codex"]["version"])


if __name__ == "__main__":
    unittest.main()
