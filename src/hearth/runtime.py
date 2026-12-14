from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path


class RuntimeProfileError(ValueError):
    """Raised when a private Hearth runtime profile is malformed or unsafe to create."""


def hearth_home() -> Path:
    """Where Hearth keeps its records and settings: HEARTH_HOME, else ~/.hearth.

    HOME stays the person's, so agents keep their own sign-ins while a run's records go elsewhere.
    """
    return Path(os.environ["HEARTH_HOME"]).expanduser() if os.environ.get("HEARTH_HOME") else Path.home() / ".hearth"


@dataclass(frozen=True)
class RuntimeProfile:
    database: Path | None = None
    # Only documents under these folders are handed to agents as recall; none set means recall is refused.
    recall_roots: tuple[Path, ...] = ()


_FORMAT = "hearth-runtime-profile-v1"
_FIELDS = {"format", "database", "recall_roots"}
_LEGACY_FIELDS = {
    "embedding_model", "index_directory", "reranker_model", "ocr_output_directory",
    "retain_ocr_output", "relationship_minimum_score", "source_roots",
}


def load_runtime_profile(path: Path) -> RuntimeProfile:
    profile_path = path.expanduser().resolve()
    try:
        payload = json.loads(profile_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeProfileError("The runtime profile file does not exist.") from exc
    except UnicodeDecodeError as exc:
        raise RuntimeProfileError("The runtime profile must be UTF-8 encoded.") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeProfileError("The runtime profile is not valid JSON.") from exc
    if not isinstance(payload, dict) or set(payload) - _FIELDS - _LEGACY_FIELDS:
        raise RuntimeProfileError("The runtime profile contains unsupported settings.")
    if payload.get("format") != _FORMAT:
        raise RuntimeProfileError("The runtime profile format is unsupported.")

    return RuntimeProfile(
        database=_profile_path(payload, "database", profile_path.parent),
        recall_roots=_profile_roots(payload, profile_path.parent),
    )


def write_runtime_profile(path: Path, profile: RuntimeProfile) -> Path:
    profile_path = path.expanduser().resolve()
    if profile_path.exists():
        raise RuntimeProfileError("Refusing to overwrite an existing runtime profile.")
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {"format": _FORMAT}
    if profile.database is not None:
        payload["database"] = str(profile.database.expanduser().resolve())
    if profile.recall_roots:
        payload["recall_roots"] = [str(value.expanduser().resolve()) for value in _unique_paths(profile.recall_roots)]
    try:
        profile_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        raise RuntimeProfileError("The runtime profile could not be created.") from exc
    return profile_path


def _profile_path(payload: dict[object, object], field: str, base_directory: Path) -> Path | None:
    value = payload.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise RuntimeProfileError(f"Runtime profile {field} must be a non-empty path string.")
    candidate = Path(value).expanduser()
    return (base_directory / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()


def _profile_roots(payload: dict[object, object], base_directory: Path) -> tuple[Path, ...]:
    value = payload.get("recall_roots")
    if value is None:
        return ()
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise RuntimeProfileError("Runtime profile recall_roots must be a list of non-empty path strings.")
    roots = []
    for item in value:
        candidate = Path(item).expanduser()
        roots.append((base_directory / candidate).resolve() if not candidate.is_absolute() else candidate.resolve())
    return _unique_paths(roots)


def _unique_paths(paths: tuple[Path, ...] | list[Path]) -> tuple[Path, ...]:
    unique: list[Path] = []
    for path in paths:
        resolved = path.expanduser().resolve()
        if resolved not in unique:
            unique.append(resolved)
    return tuple(unique)
