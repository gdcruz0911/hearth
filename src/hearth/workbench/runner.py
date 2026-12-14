"""Shared workbench plumbing for conversations: home and project paths, record I/O and locks, CLI launch, and process stop."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from ..runtime import hearth_home

# Implementer invocations, confirmed against each installed version (see the workbench specification's Run table).
# Headless workers skip the person's own CLI config and account connectors: without these flags, a 2026-10-08 run gave
# Claude workers the person's plugins, agents, and web tools (and, by the model's own report, claude.ai connectors), and Codex
# workers a browser-control server.
# "{options}" becomes the model and effort flags, "{check}" the project's check command,
# and "{prompt}" is for a CLI that cannot read the prompt on standard input.
PROVIDERS = {
    "claude": ["claude", "{options}", "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
               "--setting-sources", "", "--settings", "{settings}", "--strict-mcp-config", "--tools", "Bash,Read,Edit,Write,Glob,Grep", "--allowedTools", "Bash({check} *)"],
    "codex": ["codex", "exec", "{options}", "--json", "--ignore-user-config", "-c", "project_doc_max_bytes=0", "-c", "memories.generate_memories=false", "-c", "memories.use_memories=false", "--sandbox", "workspace-write", "-"],
    "antigravity": ["agy", "{options}", "--output-format", "stream-json", "--mode", "accept-edits", "-p", "{prompt}"],
}

# Read-only invocations for read-only conversations; each is confirmed against the installed version before first use (TEST-6).
REVIEWERS = {
    "claude": ["claude", "{options}", "-p", "--output-format", "stream-json", "--verbose", "--setting-sources", "", "--settings", "{settings}", "--strict-mcp-config",
               "--tools", "Read,Grep,Glob"],  # No --allowedTools: it would pre-allow reads outside the worktree; default mode allows only inside.
    "codex": ["codex", "exec", "{options}", "--json", "--ignore-user-config", "-c", "project_doc_max_bytes=0", "-c", "memories.generate_memories=false", "-c", "memories.use_memories=false", "--sandbox", "read-only", "-"],
    "antigravity": ["agy", "{options}", "--output-format", "stream-json", "--mode", "plan", "-p", "{prompt}"],
}

# Fallback models, pinned so a default changed in a provider's app cannot silently change what runs; a provider missing here keeps its CLI's default.
IMPLEMENT_MODELS = {"codex": "gpt-6-sol", "claude": "claude-sonnet-5-5"}

# The spec's slots: how many runs of each kind may be active at once, across all projects.
SLOTS = {"implement": 2, "support": 1}

GUARD_PATTERNS = [
    ("AWS access key", r"AKIA[0-9A-Z]{16}"),
    ("GitHub token", r"gh[pousr]_[A-Za-z0-9]{36,}"),
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("Anthropic key", r"sk-ant-[A-Za-z0-9_-]{20,}"),
    ("OpenAI key", r"sk-(?:proj-)?[A-Za-z0-9_-]{32,}"),
    ("Google API key", r"AIza[0-9A-Za-z_-]{35}"),
    ("Slack token", r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    ("absolute home path", r"/(?:Users|home)/[A-Za-z0-9._-]+/"),  # CODE-6: real local paths reveal names and layout.
]

GUIDANCE = ["AGENTS.md", "CLAUDE.md", "CODING_REQUIREMENTS.md", "CONTEXT.md", "VERIFY.md", "docs/standards"]


def parse_events(provider: str, text: str) -> dict:
    """Reduce a provider's event stream to final text, session ID, usage, and a named error."""
    result = {"final": "", "session_id": None, "usage": None, "error": None, "model": None}
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if provider == "claude":
            result["session_id"] = event.get("session_id") or result["session_id"]
            if event.get("subtype") == "init":
                result["model"] = event.get("model")
            if event.get("type") == "result":
                result.update(final=event.get("result") or "", usage=event.get("usage"))
                if event.get("is_error"):
                    result["error"] = "provider_error"
        elif provider == "codex":
            item = event.get("item") or {}
            if event.get("type") == "thread.started":
                result["session_id"] = event["thread_id"]
            elif item.get("type") == "agent_message":
                result["final"] = item["text"]
            elif event.get("type") == "turn.completed":
                result["usage"] = event.get("usage")
            elif event.get("type") in ("turn.failed", "error"):
                result["error"] = "provider_error"
        elif provider == "antigravity":
            # The conversation's ID is on every event, so a turn stopped before its result can still be resumed.
            step = event.get("step_update") if isinstance(event.get("step_update"), dict) else {}
            result["session_id"] = event.get("conversation_id") or step.get("conversation_id") or result["session_id"]
            if event.get("event") != "result":
                continue
            outcome = event["result"]
            result.update(final=outcome.get("response") or "", session_id=outcome.get("conversation_id") or result["session_id"], usage=outcome.get("usage"))
            if outcome.get("status") != "SUCCESS":
                result["error"] = "provider_error"
    if result["error"] and "authenticate" in result["final"].lower():
        result["error"] = "auth_expired"
    return result


# Settings files a Claude worker could write to widen a later run; Claude workers no longer load them, and their appearance
# is detected before every launch (detection, not the protection, which is running with no setting sources).
AGENT_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")


def _codex_home(task_dir: Path) -> Path:
    """A task's own CODEX_HOME for its Codex workers: at first only a link to the person's sign-in, so no personal AGENTS.md,
    memories, or config load, and nothing Codex keeps there reaches another task or recall scope.

    The link, not a copy: Codex rewrites auth.json in place when it refreshes tokens, so worker and person share one sign-in.
    """
    home = task_dir / "codex-home"
    home.mkdir(parents=True, exist_ok=True)
    link, real = home / "auth.json", Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    if not link.is_symlink() and not link.exists():
        link.symlink_to(real)  # A file standing in its place is reported before launch, never replaced (see _tampered).
    return home


def _claude_settings(cwd: Path) -> str:
    """Hearth's own settings for a Claude worker: no auto memory, and no instruction file above its folder or in the person's home."""
    names = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")
    excludes = [str(folder / name) for folder in cwd.parents for name in names]
    excludes += [str(Path.home() / ".claude/CLAUDE.md"), str(Path.home() / ".claude/rules/**")]
    return json.dumps({"autoMemoryEnabled": False, "claudeMdExcludes": excludes})


def _tampered(task: dict, task_dir: Path) -> tuple[str, str] | None:
    """A stop reason and why, when a launch would follow agent-written settings or changed instructions."""
    worktree = Path(task["worktree"])
    if worktree != _repo(task):  # A retro after discarding runs read-only in the person's own checkout.
        for path in AGENT_SETTINGS:
            at_base = subprocess.run(["git", "-C", str(worktree), "show", f"{task['base']}:{path}"], capture_output=True).stdout \
                if subprocess.run(["git", "-C", str(worktree), "cat-file", "-e", f"{task['base']}:{path}"], capture_output=True).returncode == 0 else None
            now = (worktree / path).read_bytes() if (worktree / path).is_file() else None
            if now != at_base:
                return "agent_settings_changed", f"{path} in the worktree differs from the task's base commit, so a worker may have changed agent settings."
    sign_in = task_dir / "codex-home/auth.json"
    if sign_in.exists() and not sign_in.is_symlink():
        return "codex_sign_in_unlinked", ("the task's Codex sign-in is a file, not the link to the person's, so a token refresh "
                                          "may have gone only to this task. Run codex login status, and codex login if it fails.")
    if "instructions" in task:
        text = (task_dir / "instructions.md").read_bytes() if (task_dir / "instructions.md").exists() else b""
        if hashlib.sha256(text).hexdigest() != task["instructions"]["sha256"]:
            return "instructions_changed", "the task's project instructions changed after it started."
    return None


def _copied(task: dict) -> list[str]:
    """Files Hearth copied into the worktree; records made before Hearth tracked them get the full candidate list."""
    return task.get("copied", GUIDANCE + [".venv"])


def _model(provider: str) -> str | None:
    """The model Hearth runs for a provider: the keeper's choice in models.json, else the pinned fallback."""
    path = _home() / "models.json"
    chosen = json.loads(path.read_text(encoding="utf-8")).get(provider) if path.exists() else None
    return chosen if isinstance(chosen, str) and chosen else IMPLEMENT_MODELS.get(provider)


def _busy(kind: str) -> int:
    """Count headless runs of this kind that are active now, across all tasks."""
    count = 0
    for path in _home().glob("tasks/*/task.json"):
        other = _read(path.parent)
        implementing = other["runs"] and (other["runs"][-1]["role"] in ("test", "implement", "fix") or other.get("session", {}).get("mode") in ("edit", "full"))
        if other["status"] == "running" and other["runs"] and bool(implementing) == (kind == "implement"):
            count += 1
    return count


# Python's import cache would otherwise land in the checkpoint of a project that does not ignore it.
NO_BYTECODE = {"PYTHONDONTWRITEBYTECODE": "1"}


def _projects() -> dict:
    return json.loads((_home() / "projects.json").read_text(encoding="utf-8"))


def _argv(template: list[str], provider: str, prompt: str, check: str, model: str | None, effort: str | None, verify: str = "",
          settings: str = "") -> list[str]:
    options = []
    if model:
        options += ["-m" if provider == "codex" else "--model", model]
    if effort:
        options += ["-c", f"model_reasoning_effort={effort}"] if provider == "codex" else ["--effort", effort]
    argv = []
    for part in template:
        argv += options if part == "{options}" else [prompt if part == "{prompt}" else settings if part == "{settings}"
                                                      else part.replace("{check}", check).replace("{verify}", verify or check)]
    return argv


TRACK_INTERVAL = 0.25  # Seconds between looks at what runs below an agent; a ps took about 10 ms with 620 processes.

RUN_MARKER = "HEARTH_RUN"  # Set to a run's own random marker for its agent, so work that leaves its process tree is still known as its own.


def _new_marker() -> str:
    return secrets.token_hex(16)


def _track(run: dict) -> None:
    """While the run's agent lives, keep a file of the processes below it, each by ID and start time. macOS hides the
    environment of its own programs, such as the zsh Claude Code runs every command through, so the marker never shows on
    them; after a crash this record is the proof that one was the run's, for what it saw. It dies with the process that launched
    the agent, and misses a command started in the last interval before the agent died."""
    threading.Thread(target=_record_below, args=(run,), daemon=True).start()


def _record_below(run: dict) -> None:
    seen = set()
    try:
        while True:
            found = _processes(_cleanup())
            if found is None and not _alive(run["pid"]):
                return  # ps cannot say, and the agent is gone.
            if found is not None:
                if not _leads(found, run["pid"], run):
                    return  # Gone or reaped: what is below it now was reparented and is not shown to be the run's.
                new = [pid for pid in _below(found, run["pid"]) if (pid, found[pid][3]) not in seen]
                seen.update((pid, found[pid][3]) for pid in new)
                if new:
                    with open(run["descendants"], "a", encoding="utf-8") as file:
                        file.write("".join(f"{pid} {int(found[pid][3])}\n" for pid in new))
            time.sleep(TRACK_INTERVAL)
    except (OSError, KeyError):
        pass  # The run goes on unrecorded. ponytail: polling, so a command started within one interval of the agent's death is missed.


def _stop(process: subprocess.Popen, run: dict, worktree: str | Path) -> dict:
    """Stop a run this process started: what it started outside its process group first, then the group, then whatever is
    left. Returns what could not be stopped or checked (see _cleanup)."""
    # Until it is reaped, its ID and group cannot be anyone else's, so an identity missing from the record is taken now. Once its
    # watcher may have reaped it, the ID may be another process's, so it is checked as any other leader is.
    if not run.get("pid_identity") and process.returncode is None:
        run = {**run, "pid_identity": _identity(process.pid)}
    identity = run.get("pid_identity")
    cleanup = _stop_leader(process.pid, lambda timeout: _waited(process, timeout),
                           lambda: identity is not None and _identity(process.pid) == identity, run, worktree)
    if not _waited(process, 1):  # Still running, as when it could not be shown to be the run: reported, never waited on.
        cleanup["refused"].append(process.pid)
    return cleanup


def _stop_pid(run: dict, worktree: str | Path) -> tuple[bool, dict]:
    """Stop a run another process started, only while its leader still has the identity recorded at launch and leads its own
    group; work carrying the run's marker is stopped either way. Returns whether the leader was shown to be that run, and
    what could not be stopped or checked."""
    pid, identity = run.get("pid"), run.get("pid_identity")
    current = _identity(pid) if pid else None
    if current is None or identity is None or current != identity or current.split()[0] != str(pid):
        # Gone, as after a crash, or not shown to be the run: only marked work can still be found, since its group may be reused.
        cleanup = _cleanup()
        if not run.get("finished"):  # A finished run's leftovers were settled when it ended; the folder may be the person's now.
            _guarded(lambda: _sweep(None, run, worktree, cleanup), cleanup)
        return current is None, cleanup

    def exited(timeout: float) -> bool:
        for _ in range(int(timeout * 10)):
            if not _alive(pid):
                return True
            time.sleep(0.1)
        return not _alive(pid)
    cleanup = _stop_leader(pid, exited, lambda: _identity(pid) == current, run, worktree)
    return not _alive(pid), cleanup


def _waited(process: subprocess.Popen, timeout: float) -> bool:
    try:
        process.wait(timeout=timeout)
        return True
    except subprocess.TimeoutExpired:
        return False


def _stop_leader(leader: int, exited, still_leader, run: dict, worktree: str | Path) -> dict:
    """End the leader's escaped work, ask its group to stop, force it after five seconds, then end everything left.

    Codex and Claude Code run their commands in groups of their own (slice 2 proof, 2026-10-18), so the group alone is not the
    run. Escaped work is ended before the leader is signalled, so an agent waiting for its command can still exit politely.
    """
    cleanup = _cleanup()
    marker = run.get("marker")
    for sig in (signal.SIGTERM, signal.SIGKILL):
        _guarded(lambda: _pause_and_end(
            lambda found: ([pid for pid in _below(found, leader) if found[pid][1] != leader] if _leads(found, leader, run) else [])
            + _marked(found, marker, cleanup, leader) + _owned(found, run, leader), cleanup), cleanup)
        if not still_leader():
            break  # Gone, and its ID may now be another process's.
        try:
            os.killpg(leader, sig)
        except ProcessLookupError:
            break
        if exited(5):
            break
    _guarded(lambda: _sweep(leader, run, worktree, cleanup), cleanup)
    return cleanup


def _leads(found: dict, leader: int, run: dict) -> bool:
    """Whether the leader's ID, as listed, is still the run's own agent: leading its group and started when recorded at launch.
    Only then does what runs below it belong to the run; once the agent is reaped, its ID and children may be another's."""
    return bool(run.get("pid_identity")) and leader in found and found[leader][1] == leader and found[leader][3] == _started(run)


def _guarded(step, cleanup: dict) -> None:
    """Run a cleanup step whose failure must never keep the agent itself from being stopped; a failure is reported."""
    try:
        step()
    except Exception:  # noqa: BLE001 - anything unexpected here, such as a process's undecodable text, is reported instead.
        cleanup["unchecked"] = True


def _sweep(leader: int | None, run: dict, worktree: str | Path, cleanup: dict | None) -> dict:
    """After the leader is gone: end its group's remaining members and anything carrying the run's marker, then list what
    still runs in the worktree since the run started, which is reported and never stopped, since the person may work there."""
    cleanup = cleanup or _cleanup()
    marker = run.get("marker")

    def left(found: dict) -> list[int]:
        # A group outlives its leader while members remain, and its ID cannot be given to a new process until they are gone;
        # while any process holds the leader's ID, the group is that process's or the leader's own, and is not touched.
        group = [pid for pid, row in found.items() if leader and leader not in found and row[1] == leader]
        return group + _marked(found, marker, cleanup, None) + _owned(found, run, None)
    _pause_and_end(left, cleanup)
    cleanup["in_folder"] = _in_folder(worktree, _started(run), cleanup)
    return cleanup


def _cleanup() -> dict:
    """refused: processes that could not be stopped; in_folder: processes started during the run that still work in its
    worktree and were not stopped; unchecked: Hearth could not list processes, so leftovers may be unknown."""
    return {"refused": [], "in_folder": [], "unchecked": False}


def _processes(cleanup: dict) -> dict[int, tuple[int, int, str, float]] | None:
    """Every process's parent, group, state, and start time; None, noted in cleanup, when ps cannot say."""
    try:
        shown = subprocess.run(["ps", "-Ao", "pid=,ppid=,pgid=,stat=,lstart="], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        shown = None
    if shown is None or shown.returncode != 0:
        cleanup["unchecked"] = True
        return None
    found = {}
    for line in shown.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) == 5 and all(field.isdigit() for field in fields[:3]):  # A line ps garbled is skipped, not the whole list.
            try:
                started = time.mktime(time.strptime(" ".join(fields[4].split()), "%a %b %d %H:%M:%S %Y"))
            except ValueError:
                continue
            found[int(fields[0])] = (int(fields[1]), int(fields[2]), fields[3], started)
    return found


def _below(found: dict, leader: int) -> list[int]:
    below, todo = [], [leader]
    while todo:
        parent = todo.pop()
        for pid, row in found.items():
            if row[0] == parent and pid not in below:
                below.append(pid)
                todo.append(pid)
    return below


def _marked(found: dict, marker: str | None, cleanup: dict, leader: int | None) -> list[int]:
    """Processes whose environment carries the run's marker, outside the leader's group. The environments read here are
    matched in memory only, never kept or shown. macOS hides the environment of its own programs, such as sleep and zsh."""
    if not marker:
        return []
    wanted, hits = f"{RUN_MARKER}={marker}", []
    if Path("/proc").is_dir():
        for pid in found:
            try:
                if wanted.encode() in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
                    hits.append(pid)
            except OSError:
                continue  # Exited, or not ours to read.
    else:
        try:  # As bytes: another process's environment need not be valid text.
            shown = subprocess.run(["ps", "-Eww", "-Ao", "pid=,command="], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            shown = None
        if shown is None or shown.returncode != 0:
            cleanup["unchecked"] = True
            return []
        for line in shown.stdout.splitlines():
            pid, _, rest = line.strip().partition(b" ")
            if pid.isdigit() and b" " + wanted.encode() + b" " in b" " + rest + b" ":
                hits.append(int(pid))
    return [pid for pid in hits if pid in found and found[pid][1] != leader and pid != os.getpid()]


def _owned(found: dict, run: dict, leader: int | None) -> list[int]:
    """Processes recorded below the run's agent (see _track) that still have the start time recorded, and what runs below them,
    outside the leader's group. Unlike the folder, this is proof they are the run's, so they are stopped."""
    try:
        rows = [line.split() for line in Path(run["descendants"]).read_text(encoding="utf-8").splitlines()]
    except (KeyError, OSError):
        return []  # Not recorded, as for a run that began before this was kept.
    recorded = [int(pid) for pid, started in (row for row in rows if len(row) == 2 and all(field.isdigit() for field in row))
                if int(pid) in found and int(found[int(pid)][3]) == int(started) >= (_started(run) or 0)]  # Never older than the agent.
    owned = recorded + [pid for root in recorded for pid in _below(found, root)]
    return [pid for pid in owned if found[pid][1] != leader and pid != os.getpid()]


def _pause_and_end(candidates, cleanup: dict) -> None:
    """Pause each candidate until none is new, so none starts more, then force-stop them all; each signal goes only to a
    process whose start time is still the one listed, re-read just before, so a reused process ID is never signalled."""
    paused: dict[int, float] = {}
    try:
        for _ in range(20):  # A process that refuses to pause could keep starting more; what is left after this is reported.
            found = _processes(cleanup)
            if found is None:
                break  # Unchecked, and noted; what is already paused is still ended below.
            new = [pid for pid in dict.fromkeys(candidates(found)) if pid not in paused and pid not in cleanup["refused"]]
            if not new:
                break
            _signal({pid: found[pid][3] for pid in new}, signal.SIGSTOP, cleanup, paused)
        else:
            found = _processes(cleanup) or {}
            cleanup["refused"] += [pid for pid in candidates(found) if pid not in paused and pid not in cleanup["refused"]]
    finally:
        _signal(paused, signal.SIGKILL, cleanup, None)  # Never leave a paused process paused.


def _signal(targets: dict[int, float], sig: int, cleanup: dict, sent: dict | None) -> None:
    """Pausing needs the process listed with its start time; ending a paused one only needs it not listed as someone else,
    since a paused process cannot exit, and its ID cannot be reused, unless something else ended it."""
    if not targets:
        return
    found = _processes(cleanup) or {}
    for pid, started in targets.items():
        if pid in found and found[pid][3] != started or pid not in found and sig != signal.SIGKILL:
            continue  # Exited, so its ID may now be another process's.
        try:
            os.kill(pid, sig)
            if sent is not None:
                sent[pid] = started
        except ProcessLookupError:
            pass
        except PermissionError:
            cleanup["refused"].append(pid)


def _started(run: dict) -> float | None:
    """When the run's agent started, by ps's own clock where recorded: Linux's ps derives start times from a boot time
    rounded to the second, so they can read up to a second early against the wall clock, and must be compared to each other."""
    try:
        return time.mktime(time.strptime(run["pid_identity"].split(None, 1)[1], "%a %b %d %H:%M:%S %Y"))
    except (KeyError, AttributeError, IndexError, ValueError):
        pass
    try:
        return datetime.fromisoformat(run["started"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _in_folder(worktree: str | Path, since: float | None, cleanup: dict) -> list[int]:
    """Processes started since the run began whose working folder is inside its worktree, other than this one."""
    if since is None or not worktree:
        return []
    root = os.path.realpath(worktree)
    found = _processes(cleanup)
    if found is None:
        return []
    folders: dict[int, str] = {}
    if Path("/proc").is_dir():
        for pid in found:
            try:
                folders[pid] = os.readlink(f"/proc/{pid}/cwd")
            except OSError:
                continue
    else:
        try:
            shown = subprocess.run(["lsof", "-nP", "-d", "cwd", "-Fpn"], capture_output=True, text=True, errors="surrogateescape",
                                   timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            cleanup["unchecked"] = True
            return []
        if shown.returncode not in (0, 1) or not shown.stdout:
            cleanup["unchecked"] = True
            return []
        pid = None
        for line in shown.stdout.splitlines():  # lsof exits 1 when some processes cannot be read; what it listed still holds.
            if line[:1] == "p" and line[1:].isdigit():
                pid = int(line[1:])
            elif line[:1] == "n" and pid is not None:
                folders[pid] = line[1:]
    return sorted(pid for pid, folder in folders.items()
                  if pid in found and pid != os.getpid() and found[pid][3] >= int(since)
                  and (os.path.realpath(folder) + os.sep).startswith(root + os.sep) and "Z" not in found[pid][2])


TASK_ID = re.compile(r"^[0-9]{8}-[0-9]{6}(-[0-9]+)?$")

DIFF_LIMIT = 400_000  # Bytes of a task's diff the dashboard shows; a larger diff is cut at a line and says so.


@contextlib.contextmanager
def _task_lock(task_dir: Path):
    """One task's state changes, across processes: a run starting, or a dashboard action applying."""
    with (task_dir / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def note_cleanup(record: dict, cleanup: dict) -> None:
    """Keep on the run record what its stop could not stop or check; nothing is added after a complete stop."""
    for key, field in (("refused", "left_running"), ("in_folder", "left_in_folder"), ("unchecked", "cleanup_unchecked")):
        if cleanup[key]:
            record[field] = cleanup[key]


def _identity(pid: int) -> str | None:
    """A process's group and start time, which a reused process ID does not share; None once it has exited."""
    shown = subprocess.run(["ps", "-o", "pgid=,lstart=", "-p", str(pid)], capture_output=True, text=True)
    return " ".join(shown.stdout.split()) or None if shown.returncode == 0 else None


def _copy_local(repo: Path, worktree: Path) -> list[str]:
    """Untracked files the agent needs, copied into a new worktree; kept out of checkpoint commits."""
    copied = []
    for name in GUIDANCE + [".venv"]:
        source = repo / name
        if source.exists() and not (worktree / name).exists():
            copied.append(name)
            if name == ".venv":
                (worktree / name).symlink_to(source)  # ponytail: shared virtualenv; a per-task one if runs install packages.
            elif source.is_dir():
                shutil.copytree(source, worktree / name)
            else:
                (worktree / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, worktree / name)
    return copied


def _repo(task: dict) -> Path:
    return Path(_projects()[task["project"]]["path"]).expanduser()


# The task record's format, written into every record; a record from a newer Hearth is refused, never guessed at (ADR-0038).
# Tasks are still written as format 1, which every earlier Hearth reads; sessions (ADR-0041) as format 2, so a Hearth from
# before them refuses them instead of treating them as tasks.
TASK_FORMAT = 2

FORMATS = {"task": 1, "session": 2}


class NewerTaskError(ValueError):
    """Raised for a task record a newer Hearth wrote."""


def _read(task_dir: Path) -> dict:
    task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    if task.get("format", 0) > TASK_FORMAT:
        raise NewerTaskError(f"Task {task_dir.name} was written by a newer Hearth (format {task['format']}; this one understands {TASK_FORMAT}).\n"
                             "Next: use the newer Hearth, or restore the backup the update made")
    pid = task["runs"][-1]["pid"] if task["runs"] else None
    if task["status"] == "running" and not _alive(pid):
        task["status"] = "interrupted"  # Displayed only; the record is not rewritten.
    return task


def _alive(pid: int | None) -> bool:
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        return False
    except PermissionError:
        return True
    return True


def _write(task_dir: Path, task: dict) -> None:
    if (task_dir / "cancel").exists():
        # A loop process holds this task in memory; whatever it writes after a cancel still records the cancel.
        task.update(status="cancelled", stop_reason="cancelled", cancelled=task.get("cancelled") or _now())
    task["format"] = FORMATS[task.get("kind", "task")]
    temporary = task_dir / "task.json.tmp"
    temporary.write_text(json.dumps(task, indent=2) + "\n", encoding="utf-8")
    temporary.replace(task_dir / "task.json")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def _home() -> Path:
    return hearth_home()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")
