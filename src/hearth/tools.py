"""The command-line tools Hearth runs, found without the login shell's PATH (ADR-0038).

An app opened from Finder starts with only /usr/bin:/bin:/usr/sbin:/sbin. The desktop backend adds the
folders a terminal on this Mac would search so Hearth can find installed provider and Git tools.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

# The login shell's own order on 2026-10-09, without its Apple-internal cryptex folders.
TOOL_DIRS = ("~/.local/bin", "/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin")

# name, what Hearth uses it for, whether Hearth requires it, and the argument that prints its version.
TOOLS = (
    ("git", "worktrees and checkpoints", True, "--version"),
    ("claude", "Claude Code", False, "--version"),
    ("codex", "Codex", False, "--version"),
    ("agy", "Antigravity", False, "--version"),
    ("gh", "pull requests and their checks", False, "--version"),
)
AGENTS = ("claude", "codex")
TIMEOUT_SECONDS = 15


def with_tool_dirs(path: str) -> str:
    """PATH with each tool folder this Mac has and PATH lacks, ahead of the rest, so Homebrew's tools win as in a terminal."""
    present = path.split(os.pathsep) if path else []
    added = [folder for folder in (os.path.expanduser(entry) for entry in TOOL_DIRS) if folder not in present and Path(folder).is_dir()]
    return os.pathsep.join(added + present)


def report() -> dict:
    """Report the paths and versions of local tools."""
    tools = []
    search = with_tool_dirs(os.environ.get("PATH", ""))  # Where the app's backend looks, without changing this process.
    for name, purpose, required, version_flag in TOOLS:
        found = shutil.which(name, path=search)
        tools.append({"name": name, "purpose": purpose, "required": required, "path": found,
                      "version": _version([found, version_flag]) if found else None})
    found = {tool["name"] for tool in tools if tool["path"]}
    return {
        "tools": tools,
        "ready": all(tool["path"] for tool in tools if tool["required"]) and any(agent in found for agent in AGENTS),
    }


def _version(argv: list[str]) -> str | None:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = (result.stdout or result.stderr).strip().splitlines()
    return lines[0] if lines else None
