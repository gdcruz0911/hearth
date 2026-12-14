"""The keeper's projects in ~/.hearth/projects.json: listed for the settings drawer, saved and removed from it.

Removing a project only drops its entry; its folder on disk is never touched.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import runner

PROVIDERS = ("claude", "codex", "antigravity")
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


class ProjectError(ValueError):
    """A project change Hearth refuses, with what to do next."""


def _file() -> Path:
    return runner._home() / "projects.json"


def _read() -> dict:
    return json.loads(_file().read_text(encoding="utf-8")) if _file().exists() else {}


def _write(projects: dict) -> None:
    # Written whole beside the real file, then swapped in, so a crash never leaves half a projects.json.
    _file().parent.mkdir(parents=True, exist_ok=True)
    temporary = _file().with_suffix(".json.tmp")
    temporary.write_text(json.dumps(projects, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, _file())


def list_projects() -> dict:
    """Every project as saved, each with `is_git` added for display only; nothing is written."""
    found = {}
    for name, project in _read().items():
        path = Path(str(project.get("path", ""))).expanduser()
        found[name] = {**project, "is_git": (path / ".git").exists()}
    return found


def save_project(name: str, path: str, providers: list[str], check: str | None = None) -> dict:
    """Create or update one project; keys Hearth does not edit here (such as turn_check or pr) are kept. Returns every project."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ProjectError("A project name uses lowercase letters, digits, - and _. Next: choose a name like my-project")
    if not isinstance(path, str) or not path.strip():
        raise ProjectError("A project needs a folder. Next: enter the folder's path")
    folder = Path(path.strip()).expanduser().resolve()
    if not folder.is_dir():
        raise ProjectError(f"{folder} is not a folder. Next: enter an existing folder's path")
    if not isinstance(providers, list) or not providers or any(item not in PROVIDERS for item in providers):
        raise ProjectError(f"A project allows at least one agent. Next: choose from {', '.join(PROVIDERS)}")
    if check is not None and not isinstance(check, str):
        raise ProjectError("A check is a shell command. Next: enter it as text, or leave it empty")
    projects = _read()
    project = {**projects.get(name, {}), "path": str(folder), "providers": [item for item in PROVIDERS if item in providers]}
    if check and check.strip():
        project["check"] = check.strip()
    else:
        project.pop("check", None)
    projects[name] = project
    _write(projects)
    return list_projects()


def delete_project(name: str) -> dict:
    """Drop one project's entry. Returns every project left."""
    projects = _read()
    if name not in projects:
        raise ProjectError(f"No project {name}. Next: choose one of: {', '.join(projects) or 'none yet'}")
    del projects[name]
    _write(projects)
    return list_projects()
