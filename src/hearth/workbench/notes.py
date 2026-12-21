"""The keeper's Markdown notes in ~/Hearth: list, read, save, rename, delete, and search, kept in step with the FTS5 index.

Only `.md` files at the root or under notes/, daily/, projects/, and reports/ are notes. Every path a caller gives is
relative to the notes root and is refused if it could reach anything else, symlinks included. The index catches up on
each list or search by comparing file size and mtime, so there is no watcher or background thread.
"""
from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

from .. import domain
from ..service import HearthService, _first_markdown_heading


FOLDERS = ("notes", "daily", "projects", "reports")
EXCLUDED = frozenset({"archive", "skills"})  # dot names such as .git are refused by the leading-dot rule
EXCERPT = 240


class NotesError(ValueError):
    """A notes request Hearth refuses; `status` is the HTTP status the dashboard gets."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def default_root() -> Path:
    return Path.home() / "Hearth"


def _relative(rel_path: object) -> PurePosixPath:
    """The note path in clean form, checked by its text alone before anything on disk is touched."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path or "\\" in rel_path:
        raise NotesError("A note path like notes/idea.md is required.")
    rel = PurePosixPath(rel_path.strip())
    if rel.is_absolute() or any(part in ("..", ".") or part.startswith(".") or part in EXCLUDED for part in rel.parts):
        raise NotesError("Note paths stay inside ~/Hearth and never name hidden, archive, or skills folders.")
    if rel.suffix != ".md":
        raise NotesError("Notes are Markdown files ending in .md.")
    if len(rel.parts) > 1 and rel.parts[0] not in FOLDERS:
        raise NotesError(f"Notes live at the top of ~/Hearth or in {', '.join(f + '/' for f in FOLDERS)}.")
    return rel


def _resolve(root: Path, rel: PurePosixPath) -> Path:
    """The note's real path; any symlink on the way, even one that stays inside the root, is refused."""
    path = root / rel
    if path.resolve() != path:
        raise NotesError("Notes cannot be read or written through a symlink.")
    return path


def _note(root: Path, rel_path: object) -> tuple[PurePosixPath, Path]:
    root = root.expanduser().resolve()
    rel = _relative(rel_path)
    return rel, _resolve(root, rel)


def _existing(root: Path, rel_path: object) -> tuple[PurePosixPath, Path]:
    rel, path = _note(root, rel_path)
    if not path.is_file():
        raise NotesError(f"No note {rel}.", 404)
    return rel, path


def _walk(root: Path) -> dict[PurePosixPath, os.stat_result]:
    """Every note on disk (relative path to stat), skipping dot names, excluded folders, and symlinks."""
    found = {}

    def add(path: Path) -> None:
        if path.suffix == ".md" and not path.name.startswith(".") and not path.is_symlink() and path.is_file():
            found[PurePosixPath(path.relative_to(root).as_posix())] = path.stat()

    if not root.is_dir():
        return found
    for path in root.iterdir():
        add(path)
    for folder in FOLDERS:
        top = root / folder
        if top.is_symlink() or not top.is_dir():
            continue
        for directory, subdirectories, files in os.walk(top):  # os.walk never follows a symlinked folder
            subdirectories[:] = [name for name in subdirectories if not name.startswith(".") and name not in EXCLUDED]
            for name in files:
                add(Path(directory) / name)
    return found


def _is_note(rel: PurePosixPath) -> bool:
    try:
        _relative(rel.as_posix())
    except NotesError:
        return False
    return True


def sync_index(service: HearthService, notes_root: Path | None = None) -> dict[str, list[str]]:
    """Index new or changed notes and drop records of deleted or blank ones, judged by size and mtime.

    Only records that are notes by the rules above are touched; anything else in hearth.sqlite, including a file the
    keeper imported from ~/Hearth/skills or ~/Hearth/archive by hand, is left as it is.
    """
    root = (notes_root or default_root()).expanduser().resolve()
    on_disk = _walk(root)
    records = {PurePosixPath(path.relative_to(root).as_posix()): stamp
               for path, stamp in service.note_records(root).items()}
    indexed, removed = [], []
    for rel in records.keys() - on_disk.keys():
        if _is_note(rel):
            # Delete by stored document ID so replacing a note with an external symlink still drops the stale record.
            service.remove_document_by_id(records[rel][0])
            removed.append(rel.as_posix())
    for rel, info in on_disk.items():
        record = records.get(rel)
        if record is not None and record[1:] == (info.st_size, info.st_mtime_ns):
            continue
        try:
            if service.index_note(root / rel, root):
                indexed.append(rel.as_posix())
            elif rel in records:
                removed.append(rel.as_posix())
        except domain.ImportError:
            continue  # unreadable or changing right now; the next sync tries again
    return {"indexed": sorted(indexed), "removed": sorted(removed)}


def _title(rel: PurePosixPath, text: str) -> str:
    return _first_markdown_heading(text) or rel.stem


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise NotesError("This note is not UTF-8 text.") from exc


def _shown_root(root: Path) -> str:
    home = Path.home().resolve()
    root = root.expanduser().resolve()
    return f"~/{root.relative_to(home).as_posix()}" if root.is_relative_to(home) else root.name


def _payload(rel: PurePosixPath, path: Path, text: str) -> dict[str, object]:
    return {"path": rel.as_posix(), "title": _title(rel, text), "content": text, "updated": int(path.stat().st_mtime),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def list_notes(service: HearthService, notes_root: Path | None = None) -> dict[str, object]:
    root = (notes_root or default_root()).expanduser().resolve()
    sync_index(service, root)
    notes = []
    for rel, info in sorted(_walk(root).items()):
        try:
            title = _title(rel, (root / rel).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, OSError):
            title = rel.stem
        notes.append({"path": rel.as_posix(), "folder": rel.parts[0] if len(rel.parts) > 1 else "", "name": rel.name,
                      "title": title, "updated": int(info.st_mtime), "size": info.st_size})
    return {"root": _shown_root(root), "folders": list(FOLDERS), "notes": notes}


def read_note(notes_root: Path | None, rel_path: object) -> dict[str, object]:
    rel, path = _existing(notes_root or default_root(), rel_path)
    return {"note": _payload(rel, path, _read(path))}


def open_note(notes_root: Path | None, rel_path: object) -> dict[str, object]:
    """Open one existing note in the keeper's default external editor (macOS `open`)."""
    rel, path = _existing(notes_root or default_root(), rel_path)
    try:
        opened = subprocess.run(["open", str(path)], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NotesError(f"Hearth could not open {rel}: {exc}", 500) from None
    if opened.returncode:
        reason = (opened.stderr or "").strip().splitlines()[-1:] or [f"open exited with {opened.returncode}"]
        raise NotesError(f"Hearth could not open {rel}: {reason[0]}", 500)
    return {"opened": rel.as_posix()}


def _index(service: HearthService, root: Path, path: Path) -> bool:
    try:
        return service.index_note(path, root)
    except domain.ImportError as exc:
        raise NotesError(f"The note was saved but not indexed: {exc}", 500) from exc


def save_note(service: HearthService, notes_root: Path | None, rel_path: object, content: object,
              expected_sha256: str | None = None) -> dict[str, object]:
    """Write the note atomically (a hidden temp file, then os.replace), then index it, or drop its record when blank."""
    if not isinstance(content, str):
        raise NotesError("Note content must be text.")
    if expected_sha256 is not None and not isinstance(expected_sha256, str):
        raise NotesError("Expected note digest must be text.")
    root = (notes_root or default_root()).expanduser().resolve()
    rel, path = _note(root, rel_path)
    if path.is_dir():
        raise NotesError(f"{rel} is a folder.")
    if expected_sha256 is not None and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256:
        raise NotesError("This note changed on disk since you opened it. Next: reopen it before saving.", 409)
    path.parent.mkdir(parents=True, exist_ok=True)
    rel, path = _note(root, rel_path)  # a folder made just now could have raced with a symlink
    descriptor, temporary = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        # mkstemp makes the file owner-only; keep an existing note's mode, and give a new one the usual 0644.
        os.chmod(temporary, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return {"note": _payload(rel, path, content), "indexed": _index(service, root, path)}


def rename_note(service: HearthService, notes_root: Path | None, old_path: object, new_path: object) -> dict[str, object]:
    root = (notes_root or default_root()).expanduser().resolve()
    old_rel, old = _existing(root, old_path)
    new_rel, new = _note(root, new_path)
    # A case-only rename on a case-insensitive disk names the same file, which is not a collision.
    if os.path.lexists(new) and not os.path.samefile(old, new):
        raise NotesError(f"{new_rel} already exists.", 409)
    new.parent.mkdir(parents=True, exist_ok=True)
    new_rel, new = _note(root, new_path)
    os.rename(old, new)
    service.remove_note(old, root)
    _index(service, root, new)
    return {"note": _payload(new_rel, new, _read(new))}


def delete_note(service: HearthService, notes_root: Path | None, rel_path: object) -> dict[str, object]:
    root = (notes_root or default_root()).expanduser().resolve()
    rel, path = _existing(root, rel_path)
    path.unlink()
    service.remove_note(path, root)
    return {"deleted": rel.as_posix()}


def search_notes(service: HearthService, notes_root: Path | None, query: object, limit: int = 8) -> dict[str, object]:
    """FTS5 hits from notes only, then notes whose path or title holds the query, up to `limit` in all."""
    if not isinstance(query, str):
        raise NotesError("A search needs text.")
    root = (notes_root or default_root()).expanduser().resolve()
    sync_index(service, root)
    if not query.strip() or limit < 1:
        return {"query": query, "hits": []}
    paths = {}
    for path, (document_id, _, _) in service.note_records(root).items():
        rel = PurePosixPath(path.relative_to(root).as_posix())
        if _is_note(rel):
            paths[document_id] = path
    hits, titles = [], {}
    for path, chunk in service.note_chunks(query, paths, limit):
        rel = PurePosixPath(path.relative_to(root).as_posix())
        if rel not in titles:
            titles[rel] = _title(rel, _read(path)) if path.is_file() else rel.stem
        hits.append({"location": rel.as_posix(), "title": titles[rel], "section": chunk.section, "chunk_id": chunk.id,
                     "excerpt": " ".join(chunk.text.split())[:EXCERPT], "source": "current"})
    needle = query.strip().lower()
    found = {hit["location"] for hit in hits}
    for rel in sorted(_walk(root)):
        if len(hits) >= limit:
            break
        if rel.as_posix() in found:
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        title = _title(rel, text)
        if needle in rel.as_posix().lower() or needle in title.lower():
            hits.append({"location": rel.as_posix(), "title": title, "section": None, "chunk_id": None,
                         "excerpt": " ".join(text.split())[:EXCERPT], "source": "current"})
    return {"query": query, "hits": hits}
