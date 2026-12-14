from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hearth.runtime import RuntimeProfile, RuntimeProfileError, load_runtime_profile, write_runtime_profile


class RuntimeProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_load_resolves_relative_paths_from_the_profile_directory(self) -> None:
        profile_path = self.root / "profiles" / "hearth.json"
        profile_path.parent.mkdir()
        profile_path.write_text(
            json.dumps(
                {
                    "format": "hearth-runtime-profile-v1",
                    "database": "runtime/hearth.sqlite",
                    "recall_roots": ["notes", "./notes", "archive"],
                }
            ),
            encoding="utf-8",
        )

        profile = load_runtime_profile(profile_path)

        self.assertEqual(profile.database, (profile_path.parent / "runtime/hearth.sqlite").resolve())
        self.assertEqual(
            profile.recall_roots,
            ((profile_path.parent / "notes").resolve(), (profile_path.parent / "archive").resolve()),
        )

    def test_legacy_settings_are_ignored_and_omitted_when_writing(self) -> None:
        source = self.root / "legacy.json"
        source.write_text(json.dumps({
            "format": "hearth-runtime-profile-v1",
            "database": "legacy.sqlite",
            "embedding_model": "models/embedder",
            "index_directory": "index",
            "reranker_model": "models/reranker",
            "ocr_output_directory": "ocr",
            "retain_ocr_output": True,
            "relationship_minimum_score": 0.81,
            "source_roots": ["Desktop"],
        }), encoding="utf-8")

        profile = load_runtime_profile(source)
        self.assertEqual(profile, RuntimeProfile(database=self.root.resolve() / "legacy.sqlite"))
        written = write_runtime_profile(self.root / "slim.json", profile)
        self.assertEqual(set(json.loads(written.read_text())), {"format", "database"})

    def test_load_rejects_invalid_recall_roots(self) -> None:
        profile = self.root / "invalid.json"
        profile.write_text(json.dumps({"format": "hearth-runtime-profile-v1", "recall_roots": [""]}), encoding="utf-8")

        with self.assertRaisesRegex(RuntimeProfileError, "recall_roots"):
            load_runtime_profile(profile)

    def test_recall_roots_round_trip_and_default_to_none(self) -> None:
        notes = self.root / "notes"
        written = write_runtime_profile(self.root / "with.json", RuntimeProfile(database=self.root / "h.sqlite", recall_roots=(notes,)))
        plain = write_runtime_profile(self.root / "without.json", RuntimeProfile(database=self.root / "h.sqlite"))

        self.assertEqual(load_runtime_profile(written).recall_roots, (notes.resolve(),))
        self.assertEqual(load_runtime_profile(plain).recall_roots, ())

    def test_write_refuses_to_overwrite_an_existing_profile(self) -> None:
        profile_path = self.root / "hearth.json"
        write_runtime_profile(profile_path, RuntimeProfile(database=self.root / "hearth.sqlite"))

        with self.assertRaisesRegex(RuntimeProfileError, "overwrite"):
            write_runtime_profile(profile_path, RuntimeProfile(database=self.root / "other.sqlite"))

    def test_load_rejects_the_retired_generator_model_setting(self) -> None:
        profile_path = self.root / "hearth.json"
        profile_path.write_text(
            json.dumps({"format": "hearth-runtime-profile-v1", "database": "hearth.sqlite", "generator_model": "models/gen"}),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(RuntimeProfileError, "unsupported settings"):
            load_runtime_profile(profile_path)
