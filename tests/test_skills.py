from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hearth.workbench import skills


class SkillsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.roots = {
            "hearth": self.base / "Hearth/skills",
            "claude": self.base / "claude/skills",
            "codex": self.base / "codex/skills",
            "agents": self.base / "agents",
            "gemini": self.base / "gemini/config/skills",
        }
        for root in self.roots.values():
            root.mkdir(parents=True)

    def write(self, root: str, name: str, content: str = "# A skill\n") -> Path:
        directory = self.roots[root] / name
        directory.mkdir()
        (directory / "SKILL.md").write_text(content, encoding="utf-8")
        return directory

    def link(self, root: str, name: str, target: Path) -> Path:
        entry = self.roots[root] / name
        entry.symlink_to(os.path.relpath(target, entry.parent), target_is_directory=True)
        return entry

    def assert_status(self, status: int, operation, *args, **kwargs) -> str:
        with self.assertRaises(skills.SkillsError) as caught:
            operation(*args, roots=self.roots, **kwargs)
        self.assertEqual(caught.exception.status, status)
        return str(caught.exception)

    def test_scan_validates_directories_and_skill_files(self) -> None:
        body = "---\nname: foo\ndescription: >-\n  Works across\n  providers.\n---\n# Skill\n"
        source = self.write("agents", "foo", body)
        entry = self.link("gemini", "foo", source)
        self.assertEqual(os.readlink(entry), "../../../agents/foo")
        self.write("hearth", "anchor")
        self.write("claude", "other")
        self.write("codex", ".system")
        (self.roots["claude"] / "synced").mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "SKILL.md").write_text("private", encoding="utf-8")
        self.link("codex", "escape", outside)
        self.link("codex", "root-itself", self.roots["agents"])
        (self.roots["codex"] / "dangling").symlink_to(outside / "missing")
        (self.roots["codex"] / "loop").symlink_to("loop")
        folder = self.roots["codex"] / "escape-file"
        folder.mkdir()
        (folder / "SKILL.md").symlink_to(outside / "SKILL.md")

        result = skills.list_skills(self.roots)

        self.assertEqual(result["roots"], list(self.roots))
        self.assertEqual([skill["name"] for skill in result["skills"]], ["anchor", "foo", "other"])
        self.assertNotIn(str(self.base), json.dumps(result))
        self.assertEqual(result["skills"][1], {
            "name": "foo", "description": "Works across providers.", "canonical": {"root": "agents"},
            "divergent": False,
            "instances": [
                {"root": "agents", "kind": "dir", "target_root": None,
                 "sha256": hashlib.sha256(body.encode()).hexdigest(), "hearth_active": "source"},
                {"root": "gemini", "kind": "symlink", "target_root": "agents",
                 "sha256": hashlib.sha256(body.encode()).hexdigest(), "hearth_active": "all"},
            ],
        })
        self.assert_status(404, skills.read_skill, "codex", "escape")
        self.assert_status(404, skills.save_skill, "codex", "escape-file", "unsafe")
        self.assertEqual((outside / "SKILL.md").read_text(), "private")

    def test_reads_and_saves_the_chosen_divergent_copy(self) -> None:
        claude = self.write("claude", "prototype", "# Claude\n")
        codex = self.write("codex", "prototype", "---\nname: misleading\ndescription: [broken\n---\n# Codex\n")
        listed = skills.list_skills(self.roots)["skills"][0]
        self.assertEqual(listed["name"], "prototype")
        self.assertNotIn("description", listed)
        self.assertTrue(listed["divergent"])
        self.assertEqual([entry["hearth_active"] for entry in listed["instances"]], ["edit/full", "standalone"])

        self.assertEqual(skills.read_skill("codex", "prototype", self.roots), {"skill": {
            "root": "codex", "name": "prototype", "kind": "dir", "target_root": None,
            "content": (codex / "SKILL.md").read_text(), "sha256": listed["instances"][1]["sha256"],
        }})
        (codex / "SKILL.md").chmod(0o640)
        saved = skills.save_skill("codex", "prototype", "# Claude\n", self.roots)
        self.assertEqual(saved["skill"]["content"], "# Claude\n")
        self.assertEqual((claude / "SKILL.md").read_text(), "# Claude\n")
        self.assertEqual((codex / "SKILL.md").stat().st_mode & 0o777, 0o640)
        self.assertFalse(skills.list_skills(self.roots)["skills"][0]["divergent"])

    def test_save_replaces_resolved_file_and_keeps_links(self) -> None:
        source = self.write("agents", "source")
        local = self.roots["hearth"] / "example"
        local.mkdir()
        (local / "SKILL.md").symlink_to(source / "SKILL.md")
        link = self.link("claude", "example", local)
        saved = skills.save_skill("claude", "example", "Café\r\n", self.roots)["skill"]
        self.assertEqual(saved["target_root"], "hearth")
        self.assertEqual(saved["content"], "Café\r\n")
        self.assertEqual((source / "SKILL.md").read_bytes(), "Café\r\n".encode())
        self.assertTrue((local / "SKILL.md").is_symlink())
        self.assertTrue(link.is_symlink())

        with patch.object(skills.os, "replace", side_effect=OSError("write failed")):
            self.assert_status(500, skills.save_skill, "claude", "example", "new")
        self.assertEqual(list(source.iterdir()), [source / "SKILL.md"])
        self.assertEqual((source / "SKILL.md").read_bytes(), "Café\r\n".encode())

    def test_validates_name_root_and_content(self) -> None:
        for name in ("", ".", ".system", "..", "a..b", "a/b", "a\\b", "bad\0name", None):
            with self.subTest(name=name):
                self.assert_status(400, skills.read_skill, "hearth", name)
        self.assert_status(400, skills.read_skill, "bogus", "foo")
        self.assert_status(400, skills.toggle_skill, "foo", "hearth", True)
        self.assert_status(400, skills.promote_skill, "gemini", "foo")
        self.assert_status(404, skills.read_skill, "hearth", "missing")
        self.write("hearth", "valid")
        self.assert_status(400, skills.save_skill, "hearth", "valid", None)

    def test_toggle_uses_hearth_first_and_can_create_the_target_root(self) -> None:
        agents = self.write("agents", "shared")
        source = self.write("hearth", "shared")
        self.roots["codex"].rmdir()
        result = skills.toggle_skill("shared", "codex", True, self.roots)["skill"]
        link = self.roots["codex"] / "shared"
        self.assertEqual(link.resolve(), source.resolve())
        self.assertEqual(result["canonical"], {"root": "hearth"})
        self.assertEqual(skills.toggle_skill("shared", "codex", True, self.roots)["skill"], result)
        link.unlink()
        self.link("codex", "shared", agents)
        skills.toggle_skill("shared", "codex", True, self.roots)
        self.assertEqual(link.resolve(), source.resolve())
        result = skills.toggle_skill("shared", "codex", False, self.roots)["skill"]
        self.assertEqual([entry["root"] for entry in result["instances"]], ["hearth", "agents"])
        self.assertFalse(link.is_symlink())
        self.assertTrue((source / "SKILL.md").is_file())

    def test_toggle_refuses_to_replace_or_disable_real_directories(self) -> None:
        local = self.write("claude", "local")
        self.assertIn("Next: click Promote.", self.assert_status(409, skills.toggle_skill, "local", "codex", True))
        self.write("hearth", "local")
        for enabled in (True, False):
            self.assert_status(409, skills.toggle_skill, "local", "claude", enabled)
        self.assertFalse(local.is_symlink())
        self.assertTrue((local / "SKILL.md").is_file())

    def test_promote_moves_the_whole_skill_and_refuses_to_overwrite(self) -> None:
        local = self.write("claude", "local")
        (local / "guide.md").write_text("guide", encoding="utf-8")
        result = skills.promote_skill("claude", "local", self.roots)["skill"]
        canonical = self.roots["hearth"] / "local"
        self.assertEqual(result["canonical"], {"root": "hearth"})
        self.assertTrue(local.is_symlink())
        self.assertEqual(local.resolve(), canonical.resolve())
        self.assertEqual((canonical / "guide.md").read_text(), "guide")
        other = self.write("codex", "local", "keep this")
        self.assert_status(409, skills.promote_skill, "codex", "local")
        self.assertEqual((other / "SKILL.md").read_text(), "keep this")

    def test_promote_refuses_an_existing_link_or_a_linked_source(self) -> None:
        source = self.write("agents", "local")
        link = self.link("gemini", "alias", source)
        alias = self.link("claude", "local", source)
        self.assert_status(409, skills.promote_skill, "claude", "local")
        message = self.assert_status(409, skills.promote_skill, "agents", "local")
        self.assertIn("gemini", message)
        self.assertIn("Next:", message)
        self.assertEqual(link.resolve(), source.resolve())
        self.assertEqual(alias.resolve(), source.resolve())
        self.assertFalse((self.roots["hearth"] / "local").exists())

    def test_promote_rolls_back_if_the_moved_skill_cannot_be_linked(self) -> None:
        local = self.write("claude", "local")
        with patch.object(Path, "symlink_to", side_effect=OSError("link failed")):
            self.assert_status(409, skills.promote_skill, "claude", "local")
        self.assertFalse((self.roots["hearth"] / "local").exists())
        self.assertEqual((local / "SKILL.md").read_text(), "# A skill\n")

    def test_delete_only_unlinks_a_symlink_even_if_it_points_outside(self) -> None:
        canonical = self.write("hearth", "shared")
        provider = self.link("gemini", "shared", canonical)
        self.assertEqual(skills.delete_skill("gemini", "shared", roots=self.roots), {
            "deleted": {"root": "gemini", "name": "shared"}, "unlinked": [],
        })
        self.assertFalse(provider.is_symlink())
        self.assertTrue((canonical / "SKILL.md").is_file())
        outside = self.base / "outside"
        outside.mkdir()
        self.link("gemini", "outside", outside)
        skills.delete_skill("gemini", "outside", roots=self.roots)
        self.assertTrue(outside.is_dir())

    def test_delete_requires_confirmation_for_direct_and_chained_dependents(self) -> None:
        canonical = self.write("hearth", "shared")
        codex = self.link("codex", "shared", canonical)
        gemini = self.link("gemini", "alias", codex)
        message = self.assert_status(409, skills.delete_skill, "hearth", "shared")
        self.assertIn("codex", message)
        self.assertIn("gemini", message)
        self.assertIn("Next: confirm unlink and remove", message)
        self.assertTrue(all(path.exists() for path in (canonical, codex, gemini)))
        result = skills.delete_skill("hearth", "shared", unlink_dependents=True, roots=self.roots)
        self.assertEqual(result, {"deleted": {"root": "hearth", "name": "shared"}, "unlinked": ["codex", "gemini"]})
        self.assertFalse(canonical.exists())
        self.assertFalse(codex.is_symlink())
        self.assertFalse(gemini.is_symlink())

    def test_save_refuses_overwriting_external_edit_when_digest_is_stale(self) -> None:
        folder = self.write("hearth", "guarded", "---\nname: guarded\n---\nV1\n")
        first = skills.read_skill("hearth", "guarded", roots=self.roots)["skill"]
        (folder / "SKILL.md").write_text("---\nname: guarded\n---\nExternal edit\n", encoding="utf-8")

        self.assert_status(409, skills.save_skill, "hearth", "guarded", "Stale\n", expected_sha256=first["sha256"])
        self.assertIn("External edit", (folder / "SKILL.md").read_text(encoding="utf-8"))
