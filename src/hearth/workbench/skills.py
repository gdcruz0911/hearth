"""Discover and manage SKILL.md files across the keeper's five skill roots."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import textwrap
from pathlib import Path

_ACTIVE = {
    "hearth": "canonical", "claude": "edit/full", "codex": "standalone",
    "agents": "source", "gemini": "all",
}
_CANONICAL = ("hearth", "agents")
_PROVIDERS = ("claude", "codex", "gemini")
_PROMOTABLE = ("claude", "codex", "agents")


class SkillsError(ValueError):
    status: int = 400

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _roots(roots: dict[str, Path] | None) -> dict[str, Path]:
    if roots is None:
        home = Path.home()
        roots = {
            "hearth": home / "Hearth/skills",
            "claude": home / ".claude/skills",
            "codex": home / ".codex/skills",
            "agents": home / ".agents/skills",
            "gemini": home / ".gemini/config/skills",
        }
    return {root: roots[root].resolve() for root in _ACTIVE if root in roots}


def _safe_name(name: str) -> bool:
    return isinstance(name, str) and bool(name) and not name.startswith(".") and not any(
        token in name for token in ("/", "\\", "..", "\0")
    )


def _entry(paths: dict[str, Path], root: str, name: str, allowed: tuple[str, ...] = tuple(_ACTIVE)) -> Path:
    if root not in allowed:
        raise SkillsError("Unknown skill root. Next: choose a supported root.")
    if not _safe_name(name):
        raise SkillsError("Invalid skill name. Next: use a single visible folder name.")
    if root not in paths:
        raise SkillsError("Skill root is missing. Next: choose an available root.", 404)
    return paths[root] / name


def _resolved(path: Path) -> Path | None:
    try:
        return path.resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError, RuntimeError):
        return None
    except OSError as error:
        # Newer Python versions report symlink loops as ELOOP even during resolution.
        if error.errno == errno.ELOOP:
            return None
        raise


def _containing_root(path: Path, roots: dict[str, Path]) -> str | None:
    matches = [root for root, directory in roots.items() if path != directory and path.is_relative_to(directory)]
    return max(matches, key=lambda root: len(roots[root].parts), default=None)


def _skill_file(entry: Path, roots: dict[str, Path]) -> tuple[Path, str | None] | None:
    directory = _resolved(entry)
    if directory is None or not (target_root := _containing_root(directory, roots)) or not directory.is_dir():
        return None
    file = _resolved(directory / "SKILL.md")
    if file is None or _containing_root(file, roots) is None or not file.is_file():
        return None
    return file, target_root if entry.is_symlink() else None


def _require_file(entry: Path, roots: dict[str, Path]) -> tuple[Path, str | None]:
    found = _skill_file(entry, roots)
    if found is None:
        raise SkillsError("Skill is missing or outside the skill roots. Next: refresh Skills.", 404)
    return found


def _frontmatter(content: str) -> dict[str, str]:
    lines = content.removeprefix("\ufeff").splitlines()
    if not lines or lines[0].rstrip() != "---":
        return {}
    fields = {}
    for index, line in enumerate(lines[1:], 1):
        if line.rstrip() in ("---", "..."):
            return fields
        match = re.fullmatch(r"(name|description):[ \t]*(.*)", line)
        if not match:
            continue
        key, value = match.groups()
        value = value.strip()
        if re.fullmatch(r"[|>][+-]?", value):
            block = []
            for continuation in lines[index + 1:]:
                if continuation and not continuation[0].isspace():
                    break
                block.append(continuation)
            value = (" " if value[0] == ">" else "\n").join(textwrap.dedent("\n".join(block)).strip().splitlines())
        elif value.startswith('"'):
            try:
                decoded, end = json.JSONDecoder().raw_decode(value)
                tail = value[end:].strip()
                if tail and not tail.startswith("#"):
                    continue
                value = decoded
            except json.JSONDecodeError:
                continue
        elif value.startswith("'"):
            quoted = re.match(r"'((?:[^']|'')*)'(?:\s+#.*)?$", value)
            if not quoted:
                continue
            value = quoted[1].replace("''", "'")
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
            if value.startswith(("[", "{", "#", "!", "*", "&")) or value.lower() in ("null", "~"):
                continue
        if value:
            fields[key] = value
    return {}  # Treat a missing closing delimiter as plain Markdown.


def _children(directory: Path) -> list[Path]:
    try:
        return list(directory.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def _summary(name: str, entries: dict[str, tuple[Path, str | None]]) -> dict:
    present = []
    instances = []
    descriptions = {}
    for root, (file, target_root) in entries.items():
        try:
            content = file.read_bytes()
        except FileNotFoundError:
            continue
        present.append(root)
        metadata = _frontmatter(content.decode("utf-8", errors="replace"))
        if "description" in metadata:
            descriptions[root] = metadata["description"]
        instances.append({
            "root": root, "kind": "symlink" if target_root else "dir", "target_root": target_root,
            "sha256": hashlib.sha256(content).hexdigest(), "hearth_active": _ACTIVE[root],
        })

    canonical = next((root for root in _CANONICAL if root in present), None)
    # Directory names are the operation keys, even when a file declares a different name.
    result = {
        "name": name, "canonical": {"root": canonical},
        "divergent": len({item["sha256"] for item in instances}) > 1, "instances": instances,
    }
    if descriptions:
        result["description"] = descriptions.get(canonical) or next(iter(descriptions.values()))
    return result


def _updated(name: str, paths: dict[str, Path]) -> dict:
    entries = {}
    for root, directory in paths.items():
        if found := _skill_file(directory / name, paths):
            entries[root] = found
    return {"skill": _summary(name, entries)}


def list_skills(roots: dict[str, Path] | None = None) -> dict:
    paths = _roots(roots)
    found = {}
    for root, directory in paths.items():
        for entry in _children(directory):
            if _safe_name(entry.name) and (resolved := _skill_file(entry, paths)):
                found.setdefault(entry.name, {})[root] = resolved
    return {"roots": list(_ACTIVE), "skills": [_summary(name, found[name]) for name in sorted(found)]}


def _detail(root: str, name: str, content: str, target_root: str | None) -> dict:
    return {"skill": {
        "root": root, "name": name, "content": content, "kind": "symlink" if target_root else "dir",
        "target_root": target_root, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }}


def read_skill(root: str, name: str, roots: dict[str, Path] | None = None) -> dict:
    paths = _roots(roots)
    file, target_root = _require_file(_entry(paths, root, name), paths)
    try:
        content = file.read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise SkillsError("Skill is missing. Next: refresh Skills.", 404) from None
    except UnicodeDecodeError:
        raise SkillsError("Skill is not UTF-8. Next: convert SKILL.md to UTF-8.") from None
    return _detail(root, name, content, target_root)


def save_skill(root: str, name: str, content: str, roots: dict[str, Path] | None = None,
               expected_sha256: str | None = None) -> dict:
    paths = _roots(roots)
    file, target_root = _require_file(_entry(paths, root, name), paths)
    if not isinstance(content, str):
        raise SkillsError("Invalid skill content. Next: enter text for SKILL.md.")
    if expected_sha256 is not None and not isinstance(expected_sha256, str):
        raise SkillsError("Invalid expected skill digest. Next: refresh Skills and retry.")
    if expected_sha256 is not None and hashlib.sha256(file.read_bytes()).hexdigest() != expected_sha256:
        raise SkillsError("SKILL.md changed on disk since you opened it. Next: refresh Skills before saving.", 409)
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        raise SkillsError("Invalid UTF-8 text. Next: correct SKILL.md and retry.") from None

    temporary = None
    try:
        mode = stat.S_IMODE(file.stat().st_mode)
        with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".skill-", delete=False) as draft:
            temporary = Path(draft.name)
            draft.write(data)
        temporary.chmod(mode)
        os.replace(temporary, file)
    except OSError:
        raise SkillsError("Could not save SKILL.md. Next: check folder access and retry.", 500) from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return _detail(root, name, content, target_root)


def open_skill(root: str, name: str, roots: dict[str, Path] | None = None) -> dict:
    """Open one skill's SKILL.md in the keeper's default external editor (macOS `open`)."""
    paths = _roots(roots)
    file, _ = _require_file(_entry(paths, root, name), paths)
    try:
        opened = subprocess.run(["open", str(file)], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SkillsError(f"Hearth could not open {name}: {exc}", 500) from None
    if opened.returncode:
        reason = (opened.stderr or "").strip().splitlines()[-1:] or [f"open exited with {opened.returncode}"]
        raise SkillsError(f"Hearth could not open {name}: {reason[0]}", 500)
    return {"opened": {"root": root, "name": name}}


def toggle_skill(name: str, target_root: str, enabled: bool, roots: dict[str, Path] | None = None) -> dict:
    paths = _roots(roots)
    entry = _entry(paths, target_root, name, _PROVIDERS)
    if not isinstance(enabled, bool):
        raise SkillsError("Invalid skill toggle. Next: choose Enable or Disable.")
    if enabled:
        source = next((path / name for root in _CANONICAL if (path := paths.get(root))
                       and _skill_file(path / name, paths)), None)
        if source is None:
            raise SkillsError(
                "Promote this skill to ~/Hearth/skills first so it has a canonical source. Next: click Promote.", 409
            )
        if entry.is_symlink():
            if _resolved(entry) != source.resolve():
                with tempfile.TemporaryDirectory(dir=entry.parent, prefix=".skill-") as directory:
                    link = Path(directory) / "link"
                    link.symlink_to(source.resolve(), target_is_directory=True)
                    os.replace(link, entry)
        elif entry.exists():
            raise SkillsError("A local folder already exists. Next: Promote it to ~/Hearth/skills or Remove it.", 409)
        else:
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.symlink_to(source.resolve(), target_is_directory=True)
    elif entry.is_symlink():
        entry.unlink()
    elif entry.exists():
        raise SkillsError("This is a local folder, not a symlink. Next: Promote to ~/Hearth/skills or Remove it.", 409)
    return _updated(name, paths)


def _dependents(paths: dict[str, Path], root: str, entry: Path) -> list[tuple[str, Path]]:
    return [(other, link) for other, directory in paths.items() if other != root
            for link in sorted(_children(directory)) if link.is_symlink() and _resolved(link) == entry]


def promote_skill(from_root: str, name: str, roots: dict[str, Path] | None = None) -> dict:
    paths = _roots(roots)
    entry = _entry(paths, from_root, name, _PROMOTABLE)
    canonical = _entry(paths, "hearth", name)
    if entry.is_symlink():
        raise SkillsError("This skill is already a symlink. Next: choose a local folder to Promote.", 409)
    if canonical.exists() or canonical.is_symlink():
        raise SkillsError("A Hearth skill with this name already exists. Next: choose which copy to keep.", 409)
    _require_file(entry, paths)
    dependents = _dependents(paths, from_root, entry)
    if dependents:
        linked = ", ".join(dict.fromkeys(root for root, _ in dependents))
        raise SkillsError(f"This skill is linked from {linked}. Next: unlink those copies before promoting.", 409)

    canonical.parent.mkdir(parents=True, exist_ok=True)
    try:
        entry.rename(canonical)
    except OSError:
        raise SkillsError("Could not move the skill into Hearth. Next: check folder access and filesystem.", 409) from None
    try:
        _require_file(canonical, paths)
        entry.symlink_to(canonical, target_is_directory=True)
    except (OSError, SkillsError):
        canonical.rename(entry)
        raise SkillsError("Could not link the promoted skill. Next: check its relative links and folder access.", 409) from None
    return _updated(name, paths)


def delete_skill(root: str, name: str, unlink_dependents: bool = False, roots: dict[str, Path] | None = None) -> dict:
    paths = _roots(roots)
    entry = _entry(paths, root, name)
    if not isinstance(unlink_dependents, bool):
        raise SkillsError("Invalid removal confirmation. Next: confirm unlink and remove.")
    unlinked = []
    if entry.is_symlink():
        entry.unlink()
    else:
        _require_file(entry, paths)
        dependents = _dependents(paths, root, entry)
        unlinked = list(dict.fromkeys(other for other, _ in dependents))
        if unlinked and not unlink_dependents:
            linked = ", ".join(unlinked)
            raise SkillsError(f"This skill is linked from {linked}. Next: confirm unlink and remove", 409)
        for _, link in dependents:
            link.unlink()
        shutil.rmtree(entry)
    return {"deleted": {"root": root, "name": name}, "unlinked": unlinked}
