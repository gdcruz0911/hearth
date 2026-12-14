"""Direct sessions (ADR-0041): create, send, resume, stop, and recover."""

from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from hearth.workbench import runner, sessions, transcript, usage

# A stand-in for both CLIs: it logs how it was called, then prints that CLI's events. FAKE_SESSION picks the
# scenario: reply (default), hang (some partial text, then waits to be stopped), detach (hang after starting work in its
# own session, as Codex runs its commands, that starts more in another), detach-wait (detach, and on SIGTERM waits for
# that work to end), term-spawn (on SIGTERM starts work in its own session, then exits; -unmarked without the run's marker),
# group-ignore (hang with a command in its group that ignores SIGTERM), chain (hang after starting a chained command through a
# shell in its own group without the run's marker), or fail. FAKE_WAIT holds any of them before its first event until ~/.fake-go exists.
FAKE = r'''
import json, os, re, sys, time
from pathlib import Path
codex = Path(sys.argv[0]).name == "codex"
if codex and sys.argv[1:3] == ["debug", "models"]:  # The catalog, read outside any turn, so it is not logged as a call.
    print(os.environ.get("FAKE_CATALOG", json.dumps({"models": [
        {"slug": "gpt-big", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}]},
        {"slug": "gpt-small", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
        {"slug": "gpt-hidden", "visibility": "hide", "supported_reasoning_levels": [{"effort": "low"}]}]})))
    sys.exit(int(os.environ.get("FAKE_CATALOG_EXIT", "0")))
stream = "--input-format" in sys.argv  # ADR-0045: Claude's edit turns keep stdin open and speak the SDK's protocol.
if stream:
    first = json.loads(sys.stdin.readline())
    if os.environ.get("FAKE_INIT") != "silent":
        print(json.dumps({"type": "control_response", "response": {"subtype": os.environ.get("FAKE_INIT", "success"),
                                                                   "request_id": first["request_id"], "response": {}}}), flush=True)
    prompt = json.loads(sys.stdin.readline())["message"]["content"]
else:
    prompt = sys.stdin.read()
scenario = os.environ.get("FAKE_SESSION", "reply")
with open(Path.home() / ".fake-session-calls.jsonl", "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "prompt": prompt, "codex_home": os.environ.get("CODEX_HOME"),
                          "no_memory": os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY")}) + "\n")
while os.environ.get("FAKE_WAIT") and not (Path.home() / ".fake-go").exists():  # Any scenario, held open until the test says go.
    time.sleep(0.05)
def emit(event):
    print(json.dumps(event), flush=True)
if not codex and os.environ.get("FAKE_MEDIA"):
    media = {"type": "image", "source": {"type": "base64", "data": os.environ["FAKE_MEDIA"]}}
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "content": [media]}]},
          "tool_use_result": {"type": "image", "file": {"base64": os.environ["FAKE_MEDIA"]}}})
args = sys.argv[1:]
model = args[args.index("-m" if codex else "--model") + 1] if ("-m" if codex else "--model") in args else None
if scenario in ("detach", "detach-wait"):
    import signal, subprocess
    work = subprocess.Popen([sys.executable, "-c", DETACHED, "1", DETACHED], start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if scenario == "detach-wait":  # Asked to stop, it waits for its command to end first, as an agent may.
        signal.signal(signal.SIGTERM, lambda *_: (work.wait(), sys.exit(0)))
if scenario in ("term-spawn", "term-spawn-unmarked"):  # Asked to stop, it starts a command in its own session, then exits.
    import signal, subprocess
    def on_term(*_):
        env = {key: value for key, value in os.environ.items() if scenario == "term-spawn" or key != "HEARTH_RUN"}
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True, env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (Path.home() / ".fake-child").write_text(str(child.pid))
        sys.exit(0)
    signal.signal(signal.SIGTERM, on_term)
if scenario == "group-ignore":  # A command in the agent's own group that ignores SIGTERM.
    import subprocess
    subprocess.Popen([sys.executable, "-c", "import os, signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                      "open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)", str(Path.home() / ".fake-child")],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env={key: value for key, value in os.environ.items() if key != "HEARTH_RUN"})  # Found by its group alone.
if scenario == "chain":
    import subprocess
    child = subprocess.Popen(["env", "-u", "HEARTH_RUN", "/bin/sh", "-c", "until [ -e go ]; do sleep 0.1; done; touch ran-after"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (Path.home() / ".fake-child").write_text(str(child.pid))
if scenario == "fail":
    print("Not logged in. Run login.", file=sys.stderr)
    sys.exit(1)
if scenario == "refuse-model":  # As each CLI refused a model it does not know, in the real runs of 2026-11-06.
    if codex:
        emit({"type": "thread.started", "thread_id": "thread-0001"})
        emit({"type": "turn.failed", "error": {"message": '{"error": {"code": "model_not_found"}}'}})
    else:
        print('[claude-code:unrecognized_model] {"model": "x"}', file=sys.stderr, flush=True)
        emit({"type": "system", "subtype": "init", "model": "x", "session_id": "claude-session-1"})
        emit({"type": "result", "result": "There's an issue with the selected model.", "is_error": True, "session_id": "claude-session-1"})
    sys.exit(1)
if scenario in ("edit", "edit-hang", "edit-go"):  # It changes a file in its worktree, as an editing turn does.
    Path("edited.txt").write_text(prompt)
while scenario == "edit-go" and not (Path.home() / ".fake-go").exists():  # Then finishes once the test says go.
    time.sleep(0.05)
if codex:
    thread = args[args.index("resume") + 1] if "resume" in args else "thread-0001"
    sandbox = args[args.index("--sandbox") + 1] if "--sandbox" in args else next(
        (re.match(r'sandbox_mode="(.*)"', value).group(1) for value in args if value.startswith("sandbox_mode=")), None)
    emit({"type": "thread.started", "thread_id": thread})
    rollout = Path(os.environ["CODEX_HOME"]) / "sessions/2026/10/13" / f"rollout-2026-10-13T00-00-00-{thread}.jsonl"
    rollout.parent.mkdir(parents=True, exist_ok=True)
    with rollout.open("a") as file:
        file.write(json.dumps({"type": "turn_context", "payload": {"model": model or "gpt-default", "sandbox_policy": {"type": sandbox}}}) + "\n")
    if scenario in ("hang", "detach", "detach-wait", "term-spawn", "term-spawn-unmarked", "group-ignore", "chain", "edit-hang"):
        time.sleep(60)
    emit({"type": "item.completed", "item": {"type": "agent_message", "text": "Hello from codex"}})
    emit({"type": "turn.completed", "usage": {}})
else:
    session = args[args.index("--resume") + 1] if "--resume" in args else "claude-session-1"
    print('[claude-code:unrecognized_model] {"model":"%s"}' % model, file=sys.stderr, flush=True)
    emit({"type": "system", "subtype": "init", "model": model, "session_id": session})
    emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}}, "session_id": session})
    if scenario in ("hang", "detach", "detach-wait", "term-spawn", "term-spawn-unmarked", "group-ignore", "chain", "edit-hang"):
        time.sleep(60)
    # FAKE_ASK: the requests it makes of its host, in order; an allowed one leaves ran-<n> holding the input it was given back.
    for number, ask in enumerate(json.loads(os.environ.get("FAKE_ASK", "[]")), 1):
        emit({"type": "control_request", **({} if ask.get("no_id") else {"request_id": f"req-{number}"}),
              "request": {"subtype": ask.get("subtype", "can_use_tool"), "tool_name": ask.get("tool", "Bash"), "tool_use_id": f"toolu-{number}",
                          "input": ask.get("input", {"command": f"echo  {number}", "description": "Say a number"}),
                          "permission_suggestions": [{"type": "addRules", "behavior": "allow"}], **ask.get("extra", {})}})
        if ask.get("nowait"):
            continue
        line = sys.stdin.readline()
        if not line:
            sys.exit(0)  # Its input ended while it waited: the prompt is cancelled.
        with open(Path.home() / ".fake-answers.jsonl", "a") as log:
            log.write(line)
        reply = json.loads(line)["response"]["response"]
        if reply["behavior"] == "allow":
            Path(f"ran-{number}").write_text(json.dumps(reply["updatedInput"]))
    emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "lo"}}, "session_id": session})
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Hello"}]}, "session_id": session})
    emit({"type": "result", "result": "Hello", "is_error": False, "session_id": session})
    if stream:
        sys.stdin.read()  # As Claude Code does: it exits once its input ends.
'''


# A stand-in for agy 1.5.28 (ADR-0052): `agy models` prints its catalog; a turn reads one stream-json line, logs how it was called,
# and prints agy's events. FAKE_SESSION picks the scenario: reply (default), hang (a piece of the reply, then waits to be stopped),
# refuse-model, or denied (a refused command, as agy reports one).
FAKE_AGY = r'''
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
if args == ["models"]:
    print("Fetching available models...", file=sys.stderr)
    print(os.environ.get("FAKE_AGY_CATALOG", "gemini-4-neon-high\tGemini 4 Neon (High)\ngemini-4-neon-low\tGemini 4 Neon (Low)\ngemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
          "gemini-4-carbon-medium\tGemini 4 Carbon (Medium)\ngemini-pro-orchestrator\tOrchestrator (Carbon)\n"
          "claude-opus-5-5-high\tClaude Opus 5.5 (High)"))
    sys.exit(0)
line = sys.stdin.readline()
rest = sys.stdin.read()
scenario = os.environ.get("FAKE_SESSION", "reply")
with open(Path.home() / ".fake-session-calls.jsonl", "a") as log:
    log.write(json.dumps({"argv": args, "cwd": os.getcwd(), "stdin": line, "rest": rest}) + "\n")
if scenario == "refuse-model":
    print('error: invalid model selection (--model "x" --effort ""): model x is not recognized as a known model or custom model in settings', file=sys.stderr)
    sys.exit(1)
conversation = args[args.index("--conversation") + 1] if "--conversation" in args else "agy-conversation-1"
def emit(event):
    print(json.dumps(event), flush=True)
def step(index, **fields):
    emit({"event": "step_update", "step_update": {"conversation_id": conversation, "step_index": index, **fields}})
emit({"event": "init", "conversation_id": conversation, "init": {"cwd": os.getcwd(), "tools": ["read_file"], "permission_mode": "request-review"}})
step(0, state="DONE", step_type="user_input")
step(1, state="ACTIVE", step_type="agent_response", text_delta="Hel")
if scenario == "hang":
    time.sleep(60)
if scenario == "denied":
    step(2, state="ACTIVE", step_type="tool", tool_name="run_command", tool_info={"parameters": {"CommandLine": "ls"}})
    step(2, state="ERROR", step_type="tool", tool_name="run_command", tool_info={"error": {"message": "permission check failed for \"ls\""}})
    print("jetski: no output produced", file=sys.stderr)
step(1, state="DONE", step_type="agent_response", text_delta="lo\n")
emit({"event": "result", "result": {"conversation_id": conversation, "status": "SUCCESS", "response": "Hello\n",
      **({"denied_actions": [{"action": "command", "display_name": "Bash"}]} if scenario == "denied" else {})}})
'''


REPORT = usage.report


# Git's automatic maintenance can run detached after a commit and still be writing .git/objects when a test's folder is
# removed, which failed CI once with "Directory not empty" (2026-10-08).
GIT_QUIET = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "gc.auto", "GIT_CONFIG_VALUE_0": "0",
             "GIT_CONFIG_KEY_1": "maintenance.auto", "GIT_CONFIG_VALUE_1": "false"}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def working_in(folder: Path) -> set[int]:
    """Processes whose working folder is inside the folder, by Hearth's own check; raises when processes could not be listed,
    so an empty answer always means none."""
    cleanup = runner._cleanup()
    found = set(runner._in_folder(folder, 0, cleanup))
    if cleanup["unchecked"]:
        raise RuntimeError("could not list processes")
    return found


class SessionTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Built once per class: each test copies this repo instead of running git init and commit, and shares the fake CLIs,
        # which only read their environment and write under the test's own HOME.
        template = tempfile.TemporaryDirectory()
        cls.addClassCleanup(template.cleanup)
        root = Path(template.name)
        cls.template_repo = root / "project"
        cls.template_repo.mkdir()
        with mock.patch.dict(os.environ, GIT_QUIET):
            git(cls.template_repo, "init", "-q", "-b", "main")
            git(cls.template_repo, "config", "user.email", "person@example.com")
            git(cls.template_repo, "config", "user.name", "Person")
            (cls.template_repo / ".gitignore").write_text("AGENTS.md\n.venv/\n", encoding="utf-8")
            (cls.template_repo / "README.md").write_text("# Project\n", encoding="utf-8")
            git(cls.template_repo, "add", "-A")
            git(cls.template_repo, "commit", "-q", "-m", "init")
        (cls.template_repo / "AGENTS.md").write_text("Run the check.\n", encoding="utf-8")
        cls.bin_dir = root / "bin"
        cls.bin_dir.mkdir()
        for name, script in (("claude", FAKE), ("codex", FAKE), ("agy", FAKE_AGY)):
            (cls.bin_dir / name).write_text(f"#!{sys.executable}\n{script}", encoding="utf-8")
            (cls.bin_dir / name).chmod(0o755)

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.repo = self.home / "project"
        shutil.copytree(self.template_repo, self.repo, symlinks=True)
        bin_dir = self.bin_dir
        # The real templates with only the program replaced, so the resume and partial-message edits act on the real flags.
        # Every agent a conversation can reach is a fake, so no test launches a real CLI or spends the keeper's quota.
        fake_agy = [sys.executable, str(Path(__file__).with_name("fake_agent.py")), "--as", "antigravity", "{options}"]
        patches = [
            mock.patch.dict(os.environ, {**GIT_QUIET, "HOME": str(self.home)}),
            mock.patch.dict(runner.PROVIDERS, {**{name: [str(bin_dir / name), *PROVIDERS[name][1:]] for name in ("claude", "codex")},
                                               "antigravity": fake_agy}),
            mock.patch.dict(runner.REVIEWERS, {**{name: [str(bin_dir / name), *REVIEWERS[name][1:]] for name in ("claude", "codex")},
                                               "antigravity": fake_agy}),
            mock.patch.object(usage, "report", return_value=[]),
            mock.patch.dict(sessions.CONVERSATION, {"claude": [str(bin_dir / "claude"), *CONVERSATION["claude"][1:]]}),
            mock.patch.dict(sessions.FULL_ACCESS, {name: [str(bin_dir / name), *FULL_ACCESS[name][1:]] for name in ("claude", "codex")}),
            mock.patch.dict(sessions.GEMINI, {mode: [str(bin_dir / "agy"), *GEMINI[mode][1:]] for mode in GEMINI}),
            mock.patch.dict(sessions._catalog, clear=True),  # Each test reads its own fake's catalog.
            mock.patch.object(sessions, "_quitting", False),  # stop_all sets it for good, as the backend then exits.
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("HEARTH_TASK", None)  # Restored by the patch; set when an agent runs this suite inside a task.
        os.environ.pop("HEARTH_HOME", None)  # Restored by the patch; a set HEARTH_HOME would move these records.
        self.write_projects(check="true", providers=("claude", "codex", "antigravity"))

    def tearDown(self) -> None:
        self.report_failure()  # Before stopping, so it shows what the failure left running.
        sessions.stop_all()  # Before the folder goes, so every turn records its end in it.
        # A run's tracker polls ps until it sees its agent gone; one left polling into the next test calls whatever that test
        # patched in for _processes, taking a call the test counted on (2026-12-09 flake).
        deadline = time.monotonic() + 5
        trackers = [thread for thread in threading.enumerate() if thread.name.endswith("(_record_below)")]
        for tracker in trackers:
            tracker.join(max(0, deadline - time.monotonic()))
        self.temporary_directory.cleanup()
        self.assertFalse([tracker for tracker in trackers if tracker.is_alive()], "A run's tracker outlived its test.")

    def report_failure(self) -> None:
        """After a failure, before cleanup ends anything: each task's runs and the processes that matter to them, by ID, group,
        and state only. Never environments or command lines, which can hold credentials or prompts."""
        result = getattr(getattr(self, "_outcome", None), "result", None)  # None under debug(), which records nothing.
        # tearDown runs as its own part, so the test's success is read from what it recorded.
        failed = result is not None and any(test is self or getattr(test, "test_case", None) is self for test, _ in result.failures + result.errors)
        if not failed or getattr(self, "_reported", False):
            return
        self._reported = True
        lines = [f"--- {self.id()} failed; what it left ---"]
        try:
            runs = []
            for path in sorted(runner._home().glob("tasks/*/task.json")):
                task = json.loads(path.read_text(encoding="utf-8"))
                lines.append(f"task {task['id']} kind={task.get('kind', 'task')} status={task['status']}")
                for run in task["runs"]:
                    if not run.get("finished"):  # A finished run's ID may be another process's by now.
                        runs.append(run.get("pid"))
                    lines.append("  run " + " ".join(f"{key}={run.get(key)}" for key in (
                        "dir", "pid", "exit_code", "outcome", "stopped_by", "finished", "left_running", "left_in_folder", "cleanup_unchecked")))
            rows = {}
            for line in subprocess.run(["ps", "-Ao", "pid=,ppid=,pgid=,stat="], capture_output=True, text=True).stdout.splitlines():
                pid, ppid, pgid, stat = line.split()
                rows[int(pid)] = (int(ppid), int(pgid), stat)
            relevant, todo = set(), [pid for pid in runs if pid in rows]
            while todo:  # Each run's process, everything below it, and everything in its group.
                pid = todo.pop()
                if pid not in relevant:
                    relevant.add(pid)
                    todo += [child for child, row in rows.items() if row[0] == pid or row[1] == pid]
            try:
                relevant |= working_in(self.home) & rows.keys()  # And what still works in the test's folder, as escaped commands do.
            except RuntimeError:
                lines.append("(could not list what works in the test's folder)")
            lines += ["process pid ppid pgid stat"] + [f"process {pid} {rows[pid][0]} {rows[pid][1]} {rows[pid][2]}" for pid in sorted(relevant)]
        except Exception as error:  # A report that cannot be made must not hide the failure it reports.
            lines.append(f"(could not report: {type(error).__name__})")
        print("\n".join(lines), file=sys.stderr)

    def write_projects(self, check: str, providers: tuple[str, ...] = ("claude",)) -> None:
        config = self.home / ".hearth/projects.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"demo": {"path": str(self.repo), "check": check, "providers": list(providers)}}), encoding="utf-8")

    def only_task_by_id(self, task_id: str) -> dict:
        return json.loads((self.home / ".hearth/tasks" / task_id / "task.json").read_text(encoding="utf-8"))

    def only_task(self) -> dict:
        (task_dir,) = (self.home / ".hearth/tasks").iterdir()
        return json.loads((task_dir / "task.json").read_text(encoding="utf-8"))


    def calls(self) -> list[dict]:
        path = self.home / ".fake-session-calls.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def new(self, provider: str = "claude", mode: str = "edit", model: str | None = "fake-model") -> str:
        return sessions.create("demo", provider, mode, model, "medium", f"request-{provider}-{mode}-{time.time_ns()}")["id"]

    def settled(self, session_id: str) -> dict:
        for _ in range(200):
            detail = sessions.detail(session_id)
            if detail["turns"] and detail["turns"][-1]["finished"]:
                return detail
            time.sleep(0.05)
        self.fail("The turn did not finish.")

    def orphan(self, *code: str) -> int:
        """A process whose parent has already exited, as a crashed backend's turn is, so the system reaps it; it runs
        Python `code` with its arguments, or sleeps."""
        command = [sys.executable, "-c", *(code or ("import time; time.sleep(60)",))]
        launcher = subprocess.run([sys.executable, "-c", f"import subprocess; print(subprocess.Popen({command!r}, start_new_session=True, "
                                   "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid)"], capture_output=True, text=True, check=True)
        pid = int(launcher.stdout)
        self.addCleanup(lambda: runner._alive(pid) and os.kill(pid, 9))
        return pid

    def started(self, session_id: str) -> None:
        events = lambda: sorted((self.home / ".hearth/tasks" / session_id / "runs").glob("*/events.jsonl"))[-1]  # noqa: E731
        for _ in range(200):
            if events().stat().st_size:
                return
            time.sleep(0.05)
        self.fail("The turn wrote nothing.")


# Work an agent started: it logs its process ID with the folder it runs in, and the first starts a second in its own session.
DETACHED = (
    "import json, os, subprocess, sys, time\n"
    "from pathlib import Path\n"
    "with open(Path.home() / '.fake-detached.jsonl', 'a') as log: log.write(json.dumps({'cwd': os.getcwd(), 'pid': os.getpid()}) + '\\n')\n"
    "if sys.argv[1] == '1': subprocess.Popen([sys.executable, '-c', sys.argv[2], '2', sys.argv[2]], start_new_session=True)\n"
    "time.sleep(60)\n"
)
FAKE = FAKE.replace("DETACHED", repr(DETACHED))
PROVIDERS, REVIEWERS = dict(runner.PROVIDERS), dict(runner.REVIEWERS)  # Taken at import, before any test patches the tables.
CONVERSATION, FULL_ACCESS, GEMINI = dict(sessions.CONVERSATION), dict(sessions.FULL_ACCESS), dict(sessions.GEMINI)


class SessionTests(SessionTestCase):
    def test_read_conversations_use_the_project_folder_without_a_branch(self) -> None:
        branches = git(self.repo, "branch", "--list")
        for folder in (self.repo, self.home / "plain", self.home / "unborn"):
            folder.mkdir(exist_ok=True)
            if folder.name == "unborn":
                git(folder, "init")
            original = self.repo
            self.repo = folder
            self.write_projects(check="exit 9", providers=("claude", "codex", "antigravity"))
            session_id = self.new("codex", "read")
            task = self.only_task_by_id(session_id)
            self.assertEqual((task["worktree"], task["branch"], task["base"]), (None, None, None))
            with mock.patch.object(sessions.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
                self.assertEqual(sessions.open_folder(session_id), {"opened": str(folder.resolve())})
            run.assert_called_once()
            self.assertEqual(sessions.changes(session_id)["files"], [])
            self.assertIsNone(sessions.changes(session_id)["diff"])
            with self.assertRaisesRegex(sessions.SessionError, "worktree"):
                sessions.publish(session_id)
            if folder != original:
                for mode in ("edit", "full"):
                    with self.assertRaisesRegex(sessions.SessionError, "Git repository with a commit"):
                        self.new("codex", mode)
            for send_id in ("send-0001", "send-0002"):
                sessions.send(session_id, "Look", send_id)
                self.assertIsNone(self.settled(session_id)["turns"][-1]["check"])
                self.assertEqual(self.calls()[-1]["cwd"], str(folder.resolve()))
                self.assertIn("--skip-git-repo-check", self.calls()[-1]["argv"])
            self.assertTrue(sessions.archive(session_id)["archived"])
            self.assertTrue(folder.is_dir())
            self.repo = original
        self.assertEqual(git(self.repo, "branch", "--list"), branches)

    def test_archive_protects_dirty_work_and_keeps_the_conversation(self) -> None:
        session_id = self.new()
        task = self.only_task()
        worktree = Path(task["worktree"])
        (worktree / "new.txt").write_text("keep me", encoding="utf-8")
        with self.assertRaises(sessions.SessionError) as refused:
            sessions.archive(session_id)
        self.assertEqual(refused.exception.status, 409)
        self.assertTrue(worktree.is_dir())
        self.assertIn(task["branch"], git(self.repo, "branch", "--list"))

        self.assertTrue(sessions.archive(session_id, force=True)["archived"])
        self.assertFalse(worktree.exists())
        self.assertNotIn(task["branch"], git(self.repo, "branch", "--list"))
        self.assertEqual(sessions.listing()["sessions"], [])
        self.assertEqual([row["id"] for row in sessions.listing(include_archived=True)["sessions"]], [session_id])
        self.assertTrue(sessions.archive(session_id)["archived"])
        self.assertTrue(sessions.detail(session_id)["archived"])
        with self.assertRaisesRegex(sessions.SessionError, "archived"):
            sessions.send(session_id, "Hello", "send-0001")
        self.assertTrue(sessions.archive(self.new())["archived"])

    def test_archive_refuses_a_running_turn_even_with_force(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_WAIT": "1"}):
            session_id = self.new()
            sessions.send(session_id, "Look", "send-0001")
            with self.assertRaises(sessions.SessionError) as refused:
                sessions.archive(session_id, force=True)
            self.assertEqual(refused.exception.status, 409)
            (self.home / ".fake-go").touch()
            self.settled(session_id)

    def test_attachments_stay_out_of_messages_and_reach_each_cli(self) -> None:
        local = self.home / "local [x]* file.txt"
        local.write_text("local text", encoding="utf-8")
        content = b"%PDF-1.7\nattachment"
        encoded = base64.b64encode(content).decode()
        image = {"name": "uploaded.png", "data_base64": "c2NyZWVuc2hvdA=="}
        for provider in sessions.PROVIDERS:
            with self.subTest(provider=provider):
                session_id = self.new(provider, "read")
                attachments = [{"name": local.name, "path": str(local)}, {"name": "uploaded.pdf", "data_base64": encoded}, image]
                with mock.patch.dict(os.environ, {"FAKE_MEDIA": image["data_base64"]}):
                    sessions.send(session_id, "Look at these", "send-0001", attachments=attachments)
                turn = self.settled(session_id)["turns"][0]
                stored = turn["attachments"]
                self.assertEqual([item["name"] for item in stored], [local.name, "uploaded.pdf", "uploaded.png"])
                self.assertEqual(Path(stored[0]["path"]), local.resolve())
                self.assertEqual(Path(stored[1]["path"]).read_bytes(), content)
                self.assertEqual(Path(stored[1]["path"]).parent, sessions._dir(session_id).resolve() / "attachments")
                self.assertEqual(turn["message"], "Look at these")
                self.assertNotIn(encoded, json.dumps(self.only_task_by_id(session_id)))
                call = self.calls()[-1]
                prompt = call["prompt"] if provider != "antigravity" else json.loads(call["stdin"])["message"]["content"]
                self.assertTrue(prompt.endswith("\n\nLook at these"))
                self.assertTrue(all(item["path"] in prompt for item in stored))
                self.assertNotIn(encoded, prompt)
                if provider == "claude":
                    settings = json.loads(call["argv"][call["argv"].index("--settings") + 1])
                    self.assertTrue(settings["permissions"]["allow"][0].endswith(r"/local\ \[x\]\*\ file.txt)"))
                    events = sessions._dir(session_id) / "runs" / turn["dir"] / "events.jsonl"
                    self.assertNotIn(image["data_base64"], events.read_text(encoding="utf-8"))
                elif provider == "codex":
                    self.assertEqual(call["argv"][call["argv"].index("--image") + 1], stored[2]["path"])
                sessions.send(session_id, "Look at these", "send-0001", attachments=attachments)
                self.assertEqual(len(sessions.detail(session_id)["turns"]), 1)

    def test_queue_keeps_uploads_through_automatic_send(self) -> None:
        session_id = self.new()
        with mock.patch.dict(os.environ, {"FAKE_WAIT": "1"}):
            sessions.send(session_id, "First", "send-0001")
            attachments = [{"name": "image.png", "data_base64": "c2NyZWVuc2hvdA=="}]
            waiting = sessions.queue(session_id, "Then look at this", "send-0002", attachments=attachments)["queued"]
            self.assertEqual(sessions.queue(session_id, "Then look at this", "send-0002", attachments=attachments)["queued"], waiting)
            self.assertNotIn(attachments[0]["data_base64"], json.dumps(waiting))
            (self.home / ".fake-go").touch()
            for _ in range(200):
                detail = sessions.detail(session_id)
                if detail["turn_count"] == 2 and detail["turns"][1]["finished"]:
                    break
                time.sleep(0.05)
            self.assertIsNone(detail["queued"])
            self.assertEqual(detail["turns"][1]["attachments"], waiting["attachments"])
            self.assertIn(waiting["attachments"][0]["path"], self.calls()[-1]["prompt"])

    def test_invalid_attachments_leave_no_turn_or_uploaded_file(self) -> None:
        session_id = self.new()
        examples = [{"name": "../bad.pdf", "data_base64": "eA=="}, {"name": "bad.pdf", "data_base64": "%bad"},
                    {"name": "directory", "path": str(self.home)}, {"name": "missing", "path": str(self.home / "missing")},
                    {"name": "large", "data_base64": "eHh4eHh4eHh4eA=="}]
        for attachment in examples:
            with self.subTest(attachment=attachment), mock.patch.object(sessions, "ATTACHMENT_BYTES", 8):
                with self.assertRaises(sessions.SessionError):
                    sessions.send(session_id, "Look at these", "send-0001",
                                  attachments=[{"name": "valid.pdf", "data_base64": "eA=="}, attachment])
        self.assertEqual(sessions.detail(session_id)["turns"], [])
        self.assertFalse((sessions._dir(session_id) / "attachments").exists())

    def test_uploads_cannot_follow_symlinks_or_overwrite_an_existing_attachment(self) -> None:
        session_id = self.new()
        directory = sessions._dir(session_id) / "attachments"
        directory.symlink_to(self.home, target_is_directory=True)
        upload = [{"name": "report.pdf", "data_base64": "eA=="}]
        with self.assertRaises(sessions.SessionError):
            sessions.send(session_id, "Look", "send-0001", attachments=upload)
        self.assertFalse((self.home / "report.pdf").exists())
        directory.unlink()
        directory.mkdir()
        original = directory / "report.pdf"
        original.write_bytes(b"older attachment")
        sessions.send(session_id, "Look", "send-0001", attachments=upload)
        attached = self.settled(session_id)["turns"][0]["attachments"][0]
        self.assertEqual(original.read_bytes(), b"older attachment")
        self.assertEqual(Path(attached["path"]).read_bytes(), b"x")

    def test_command_guidance_matches_the_cli_and_mode_before_the_first_turn(self) -> None:
        check = "python -m unittest discover -s tests"
        self.write_projects(check=check, providers=("claude", "codex"))
        for provider, mode in (("claude", "edit"), ("claude", "read"), ("codex", "edit"), ("codex", "read")):
            with self.subTest(provider=provider, mode=mode):
                commands = sessions.detail(self.new(provider, mode))["commands"]
                self.assertIsNone(commands["check"])  # ADR-0046: with no turn_check, nothing runs without asking.
                self.assertEqual(commands.get("host_check"), check if mode == "edit" else None)
                if provider == "codex":
                    self.assertIn("workspace-write" if mode == "edit" else "read-only", commands["description"])
                elif mode == "read":
                    self.assertIn("Shell commands are unavailable", commands["description"])
        self.assertEqual(self.calls(), [])

    def test_command_guidance_and_launch_allow_no_command_unasked_without_a_turn_check(self) -> None:
        self.write_projects(check="")
        session_id = self.new()
        self.assertIsNone(sessions.detail(session_id)["commands"]["check"])
        sessions.send(session_id, "Say hello", "send-0001")
        self.settled(session_id)
        self.assertNotIn("--allowedTools", self.calls()[0]["argv"])

    def test_the_list_works_before_any_project_is_added(self) -> None:
        (self.home / ".hearth/projects.json").unlink()
        self.assertEqual(sessions.listing()["options"]["projects"], {})

    def real_usage(self) -> None:
        patch = mock.patch.object(usage, "report", REPORT)  # setUp stubs it to nothing; these tests read the real files.
        patch.start()
        self.addCleanup(patch.stop)

    def write_claude_usage(self, line: str) -> None:
        self.real_usage()
        samples = self.home / ".hearth/usage/claude-limits.jsonl"
        samples.parent.mkdir(parents=True, exist_ok=True)
        samples.write_text(line + "\n", encoding="utf-8")

    def test_a_conversation_sends_at_full_usage(self) -> None:
        window = {"used_percentage": 100, "resets_at": time.time() + 3600}  # A future reset: an expired window reads as no data.
        self.write_claude_usage(json.dumps({"rate_limits": {"five_hour": window, "seven_day": window}}))
        self.assertEqual([row["five_hour"] for row in sessions.listing()["usage"] if row["provider"] == "claude"], [100])

        session_id = self.new()
        sessions.send(session_id, "Say hello", "send-0001")
        self.settled(session_id)
        self.assertEqual(len(self.calls()), 1)

    def test_usage_without_a_sample_is_listed_as_missing_and_not_as_zero(self) -> None:
        self.real_usage()
        rows = sessions.listing()["usage"]
        self.assertEqual({row["provider"] for row in rows}, {"claude", "codex"})
        for row in rows:
            self.assertIsNone(row["five_hour"])
            self.assertIsNone(row["week"])

    def test_an_unreadable_usage_log_never_stops_the_list_or_a_send_or_hides_the_other_agent(self) -> None:
        self.write_claude_usage('{"rate_limits": {"five_hour"')  # The statusline may be mid-write.
        week = {"used_percent": 46, "resets_at": time.time() + 3600}
        codex = self.home / ".codex/sessions/2026/12/01/rollout.jsonl"
        codex.parent.mkdir(parents=True)
        codex.write_text(json.dumps({"timestamp": "2026-12-01T10:00:00+00:00",
                                     "payload": {"type": "token_count", "rate_limits": {"secondary": week}}}) + "\n", encoding="utf-8")
        rows = {row["provider"]: row["week"] for row in sessions.listing()["usage"]}
        self.assertEqual(rows, {"claude": None, "codex": 46})
        session_id = self.new()
        sessions.send(session_id, "Say hello", "send-0001")
        self.settled(session_id)
        self.assertEqual(len(self.calls()), 1)

    def test_claude_use_comes_from_hearths_own_claude_runs_when_newer_than_the_status_line(self) -> None:
        old = {"used_percentage": 10, "resets_at": time.time() + 3600}
        self.write_claude_usage(json.dumps({"at": int(time.time()) - 600, "rate_limits": {"five_hour": old, "seven_day": old}}))
        run = self.home / ".hearth/tasks/20261201-100000/runs/01-session-claude/events.jsonl"
        run.parent.mkdir(parents=True)
        resets = int(time.time()) + 3600
        run.write_text("\n".join([
            json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
                "five_hour": {"utilization": 0.07, "resetsAt": resets}, "seven_day": {"utilization": 0.5, "resetsAt": resets}}}}),
            '{"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows"',  # Mid-write: the whole line before it answers.
        ]) + "\n", encoding="utf-8")

        claude = next(row for row in sessions.listing()["usage"] if row["provider"] == "claude")

        self.assertEqual((claude["five_hour"], claude["week"]), (7.0, 50.0))
        self.write_claude_usage(json.dumps({"at": int(time.time()) + 600, "rate_limits": {"five_hour": old, "seven_day": old}}))
        claude = next(row for row in sessions.listing()["usage"] if row["provider"] == "claude")
        self.assertEqual((claude["five_hour"], claude["week"]), (10, 10))  # A newer status line sample wins.

    def test_starting_a_conversation_runs_nothing_and_the_same_request_makes_one(self) -> None:
        first = sessions.create("demo", "claude", "edit", None, "medium", "request-0001")
        again = sessions.create("demo", "claude", "edit", None, "medium", "request-0001")

        self.assertEqual(first["id"], again["id"])
        self.assertEqual(self.calls(), [])
        self.assertIsNone(first["status"])
        record = self.only_task()
        self.assertEqual((record["kind"], record["runs"], record["session"]["model"]), ("session", [], "claude-sonnet-5-5"))
        self.assertTrue(Path(record["worktree"], "README.md").exists())

    def test_a_turn_streams_partial_text_and_records_the_reported_model_and_warning(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "Say hello", "send-0001")
        turn = self.settled(session_id)["turns"][0]

        (call,) = self.calls()
        self.assertIn("--include-partial-messages", call["argv"])
        self.assertEqual(call["prompt"], "Say hello")  # On stdin, never in the argument list.
        self.assertNotIn("Say hello", call["argv"])
        self.assertEqual((turn["outcome"], turn["model"], turn["model_used"]), ("done", "fake-model", "fake-model"))
        self.assertIn("unrecognized_model", turn["warnings"][0])
        items = transcript.read(session_id, turn["dir"], 0)["items"]
        self.assertEqual([item["text"] for item in items if item["kind"] in ("delta", "message")], ["Hel", "lo", "Hello"])
        self.assertEqual(sessions.detail(session_id)["status"], "done")

    def test_the_second_turn_resumes_claude_with_the_same_restrictions(self) -> None:
        session_id = self.new(mode="read")
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Two", "send-0002")
        self.settled(session_id)

        first, second = self.calls()
        self.assertEqual(second["argv"][:2], ["--resume", "claude-session-1"])
        self.assertEqual(second["argv"][2:], first["argv"])  # Same tools, settings, and model; only the resume is added.
        self.assertIn("Read,Grep,Glob", second["argv"])

    def test_codex_resumes_with_the_sandbox_through_config_and_reports_its_recorded_model(self) -> None:
        session_id = self.new("codex", "read", model=None)
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Two", "send-0002")
        turns = self.settled(session_id)["turns"]

        first, second = self.calls()
        self.assertEqual(first["argv"][first["argv"].index("--sandbox") + 1], "read-only")
        self.assertEqual(second["argv"][:3], ["exec", "resume", "thread-0001"])
        self.assertNotIn("--sandbox", second["argv"])
        self.assertIn('sandbox_mode="read-only"', second["argv"])
        self.assertEqual(second["codex_home"], str(self.home / ".hearth/tasks" / session_id / "codex-home"))
        self.assertEqual([(turn["model"], turn["model_used"], turn["sandbox_used"]) for turn in turns],
                         [("gpt-6-sol", "gpt-6-sol", "read-only")] * 2)

    def test_codex_says_not_reported_when_its_session_record_is_missing(self) -> None:
        self.assertEqual(sessions._codex_context(self.home, "thread-none"), (None, None))
        self.assertEqual(sessions._codex_context(self.home, None), (None, None))

    def test_a_retried_send_starts_the_turn_once(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "Say hello", "send-0001")
        sessions.send(session_id, "Say hello", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Say hello", "send-0001")

        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(len(sessions.detail(session_id)["turns"]), 1)

    def test_a_turn_being_launched_reads_as_running_not_interrupted(self) -> None:
        session_id = self.new()
        seen, launch = [], sessions._launch

        def launched(*args, **kwargs):
            process = launch(*args, **kwargs)
            seen.append(sessions.detail(session_id)["status"])  # What a poll is told before the turn's process ID is recorded.
            return process

        with mock.patch.object(sessions, "_launch", launched):
            sessions.send(session_id, "Say hello", "send-0001")
        self.settled(session_id)

        self.assertEqual(seen, ["running"])

    def test_a_turn_being_settled_reads_as_running_not_interrupted(self) -> None:
        session_id = self.new()
        seen, parse = [], runner.parse_events

        def parsed(*args, **kwargs):
            seen.append(sessions.detail(session_id)["status"])  # What a poll is told after the CLI exits, before its end is recorded.
            return parse(*args, **kwargs)

        with mock.patch.object(runner, "parse_events", parsed):
            sessions.send(session_id, "Say hello", "send-0001")
            self.settled(session_id)

        self.assertEqual(seen, ["running"])
        self.assertEqual(sessions.detail(session_id)["status"], "done")

    def test_a_new_message_while_a_turn_runs_is_refused(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new()
        sessions.send(session_id, "Wait", "send-0001")

        with self.assertRaises(sessions.SessionError) as refused:
            sessions.send(session_id, "Another", "send-0002")
        self.assertEqual(refused.exception.status, 409)

    def test_stop_keeps_the_partial_reply_and_leaves_no_process(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new()
        sessions.send(session_id, "Wait", "send-0001")
        self.started(session_id)
        pid = runner._read(self.home / ".hearth/tasks" / session_id)["runs"][-1]["pid"]

        sessions.stop(session_id, "01-session-claude")
        again = sessions.stop(session_id, "01-session-claude")  # Stopping twice is harmless.

        turn = sessions.detail(session_id)["turns"][0]
        self.assertEqual((turn["outcome"], turn["stopped_by"], again["status"]), ("cancelled", "keeper", "cancelled"))
        self.assertFalse(runner._alive(pid))
        items = transcript.read(session_id, turn["dir"], 0)["items"]
        self.assertIn({"kind": "delta", "text": "Hel"}, items)
        self.assertEqual(self.only_task()["status"], "done")  # Ready for the next message, and never blocks an update.

    def test_quitting_stops_the_active_turn(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new()
        sessions.send(session_id, "Wait", "send-0001")
        self.started(session_id)

        sessions.stop_all()

        turn = sessions.detail(session_id)["turns"][0]
        self.assertEqual((turn["outcome"], turn["stopped_by"]), ("cancelled", "quit"))
        self.assertEqual(sessions._active, {})

    def test_stop_also_ends_work_the_agent_started_in_another_session(self) -> None:
        os.environ["FAKE_SESSION"] = "detach"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        work = self.detached(session_id)

        sessions.stop(session_id, "01-session-codex")

        self.assertEqual(sessions.detail(session_id)["turns"][0]["outcome"], "cancelled")
        self.assertEqual([pid for pid in work if runner._alive(pid)], [])

    def test_a_crashed_turns_chained_command_is_stopped_though_its_shell_hides_its_marker(self) -> None:
        os.environ["FAKE_SESSION"] = "chain"
        session_id = self.new()
        task_dir = self.home / ".hearth/tasks" / session_id
        sessions.send(session_id, "Run the chain", "send-0001")
        self.started(session_id)
        child = self.home / ".fake-child"
        run = runner._read(task_dir)["runs"][-1]
        for _ in range(200):
            recorded = Path(run["descendants"]).read_text(encoding="utf-8") if Path(run["descendants"]).exists() else ""
            if child.exists() and child.read_text(encoding="utf-8") and f"{child.read_text(encoding='utf-8')} " in recorded:
                break
            time.sleep(0.05)
        wrapper = int(child.read_text(encoding="utf-8"))
        self.addCleanup(lambda: runner._alive(wrapper) and os.kill(wrapper, 9))
        os.kill(run["pid"], signal.SIGKILL)
        self.settled(session_id)

        runner._stop_pid(run, runner._read(task_dir)["worktree"])  # What recovery does for a turn whose backend crashed with it.

        (Path(runner._read(task_dir)["worktree"]) / "go").touch()  # Lets the chain's next command run, if its shell survived.
        time.sleep(1)
        self.assertFalse(runner._alive(wrapper))
        self.assertFalse((Path(runner._read(task_dir)["worktree"]) / "ran-after").exists())

    def test_stop_ends_the_agents_work_before_the_agent_so_an_agent_waiting_for_it_exits_at_once(self) -> None:
        os.environ["FAKE_SESSION"] = "detach-wait"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        work = self.detached(session_id)

        started = time.monotonic()
        sessions.stop(session_id, "01-session-codex")

        self.assertLess(time.monotonic() - started, 4)  # Within the polite wait, so the agent was not forced.
        self.assertEqual([pid for pid in work if runner._alive(pid)], [])

    def test_quitting_also_ends_work_the_agent_started_in_another_session(self) -> None:
        os.environ["FAKE_SESSION"] = "detach"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        work = self.detached(session_id)

        sessions.stop_all()

        self.assertEqual([pid for pid in work if runner._alive(pid)], [])

    def test_a_stop_that_cannot_end_the_agents_work_says_so(self) -> None:
        os.environ["FAKE_SESSION"] = "detach"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        work = self.detached(session_id)
        self.addCleanup(lambda: [os.kill(pid, 9) for pid in work if runner._alive(pid)])
        kill = os.kill

        def refusing(pid: int, sig: int) -> None:
            if sig == signal.SIGKILL and pid in work:
                raise PermissionError(pid)  # As a process of another user's would.
            kill(pid, sig)
        with mock.patch.object(runner.os, "kill", refusing):
            sessions.stop(session_id, "01-session-codex")

        turn = sessions.detail(session_id)["turns"][0]
        self.assertEqual((turn["outcome"], sorted(turn["left_running"])), ("cancelled", sorted(work)))

    def test_work_an_agent_starts_while_stopping_is_ended_by_its_marker(self) -> None:
        os.environ["FAKE_SESSION"] = "term-spawn"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        self.started(session_id)

        sessions.stop(session_id, "01-session-codex")

        child = int((self.home / ".fake-child").read_text())
        self.addCleanup(lambda: runner._alive(child) and os.kill(child, 9))
        turn = sessions.detail(session_id)["turns"][0]
        self.assertFalse(runner._alive(child))
        self.assertEqual((turn["outcome"], turn["left_running"], turn["left_in_folder"]), ("cancelled", None, None))

    def test_work_without_the_marker_left_in_the_folder_is_reported_not_stopped(self) -> None:
        os.environ["FAKE_SESSION"] = "term-spawn-unmarked"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        self.started(session_id)

        sessions.stop(session_id, "01-session-codex")

        child = int((self.home / ".fake-child").read_text())
        self.addCleanup(lambda: runner._alive(child) and os.kill(child, 9))
        self.assertTrue(self.running(child))  # Hearth cannot tell it from the person's own work there, so it is left alone.
        turn = sessions.detail(session_id)["turns"][0]
        self.assertEqual(turn["left_in_folder"], [child], {key: turn[key] for key in ("left_running", "cleanup_unchecked", "started")})

    def test_a_command_in_the_agents_group_that_ignores_sigterm_is_still_stopped(self) -> None:
        os.environ["FAKE_SESSION"] = "group-ignore"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        pid_file = self.home / ".fake-child"
        for _ in range(200):
            if pid_file.exists() and pid_file.read_text():
                break
            time.sleep(0.05)
        child = int(pid_file.read_text())
        self.addCleanup(lambda: runner._alive(child) and os.kill(child, 9))

        sessions.stop(session_id, "01-session-codex")

        for _ in range(40):  # Its parent is gone, so the system reaps it shortly after.
            if not runner._alive(child):
                break
            time.sleep(0.05)
        self.assertFalse(runner._alive(child))

    def test_a_process_whose_start_time_changed_is_never_signalled(self) -> None:
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        listed = runner._processes(runner._cleanup())
        processes = runner._processes
        calls = []

        def first_listing_from_before(cleanup: dict) -> dict:  # As if the listed process had exited and its ID been reused.
            if threading.current_thread() is not threading.main_thread():
                return processes(cleanup)  # Not the call under test.
            calls.append(1)
            found = processes(cleanup)
            if len(calls) == 1:
                found[other.pid] = (*found[other.pid][:3], listed[other.pid][3] - 100)
            return found
        cleanup = runner._cleanup()
        with mock.patch.object(runner, "_processes", first_listing_from_before):
            runner._pause_and_end(lambda found: [other.pid] if len(calls) == 1 else [], cleanup)  # Listed only before the reuse.

        state = subprocess.run(["ps", "-o", "stat=", "-p", str(other.pid)], capture_output=True, text=True).stdout
        self.assertIsNone(other.poll())
        self.assertNotIn("T", state)  # Neither paused nor killed.

    def test_a_listing_that_fails_after_pausing_still_ends_what_was_paused(self) -> None:
        work = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(lambda: (work.kill(), work.wait()))
        processes = runner._processes
        calls = []

        def failing_from_the_third(cleanup: dict) -> dict | None:  # Listed, paused, then ps stops answering.
            if threading.current_thread() is not threading.main_thread():
                return processes(cleanup)  # Not the call under test.
            calls.append(1)
            if len(calls) >= 3:
                cleanup["unchecked"] = True
                return None
            return processes(cleanup)
        cleanup = runner._cleanup()
        with mock.patch.object(runner, "_processes", failing_from_the_third):
            tracker = threading.Thread(target=runner._processes, args=(runner._cleanup(),))  # As a tracker another test left polling.
            tracker.start()
            tracker.join()
            runner._pause_and_end(lambda found: [work.pid], cleanup)

        self.assertEqual(work.wait(timeout=5), -signal.SIGKILL)  # Ended, never left paused.
        self.assertTrue(cleanup["unchecked"])

    def test_an_environment_that_is_not_text_does_not_stop_the_search(self) -> None:
        odd = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                               env={**os.environb, b"HEARTH_TEST_ODD": b"\xff\xfe"})
        self.addCleanup(lambda: (odd.kill(), odd.wait()))
        time.sleep(0.2)
        cleanup = runner._cleanup()

        found = runner._processes(cleanup)
        self.assertEqual(runner._marked(found, "not-anyones", cleanup, None), [])
        self.assertFalse(cleanup["unchecked"])

    def test_recovery_does_not_force_a_process_that_stopped_being_the_turn(self) -> None:
        stubborn = self.orphan("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)")
        time.sleep(0.3)  # Ignoring SIGTERM before it is sent.
        run = {"pid": stubborn, "pid_identity": runner._identity(stubborn), "started": runner._now(), "marker": None}
        identity = runner._identity
        calls = []

        def changed_after_the_first(pid: int) -> str | None:  # As if it exited during the polite wait and its ID was reused.
            calls.append(pid)
            return identity(pid) if len(calls) <= 2 else "another process"
        with mock.patch.object(runner, "_identity", changed_after_the_first):
            runner._stop_pid(run, "")

        self.assertTrue(self.running(stubborn))  # The force was not sent to what might be someone else.

    def test_a_stop_after_the_watcher_reaped_the_turn_spares_whatever_took_its_id(self) -> None:
        # The turn's own process object, already reaped by its watcher, still names the turn's ID, which a replacement now
        # holds: a leader of its own group, started later than the turn recorded, with a command in another group below it.
        turn = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"], start_new_session=True)
        recorded = runner._identity(turn.pid).split(None, 1)[1]  # Its start time.
        turn.wait()
        time.sleep(1.1)  # A reused ID belongs to a process started later; ps shows start times to the second.
        replacement = subprocess.Popen([sys.executable, "-c", "import subprocess, sys, time; child = subprocess.Popen([sys.executable, '-c', "
                                        "'import time; time.sleep(60)'], start_new_session=True); print(child.pid, flush=True); time.sleep(60)"],
                                       stdout=subprocess.PIPE, text=True, start_new_session=True)
        child = int(replacement.stdout.readline())
        self.addCleanup(lambda: (runner._alive(child) and os.kill(child, 9), replacement.kill(), replacement.wait(), replacement.stdout.close()))
        turn.pid = replacement.pid  # The reuse itself cannot be arranged, so the reaped turn is pointed at the replacement.
        run = {"pid": replacement.pid, "pid_identity": f"{replacement.pid} {recorded}", "started": runner._now(), "marker": None}

        cleanup = runner._stop(turn, run, "")

        self.assertTrue(self.running(child))  # Not the turn's command: its ancestry runs through a process that is not the turn.
        self.assertIsNone(replacement.poll())  # Nor was the replacement's group signalled.
        self.assertEqual(cleanup["refused"], [])  # The turn itself has ended; the replacement is not reported as its own.

    def test_a_live_turn_whose_identity_was_never_recorded_is_still_stopped(self) -> None:
        # An unreaped child's ID cannot be another's, so a stop takes the identity it lacks; one that cannot be taken, as when
        # ps fails, leaves the turn unsignalled and reported, without waiting on it.
        for shown in (True, False):
            with self.subTest(identity_shown=shown):
                agent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
                self.addCleanup(lambda agent=agent: (agent.kill(), agent.wait()))
                run = {"pid": agent.pid, "pid_identity": None, "started": runner._now(), "marker": None}
                started = time.monotonic()
                with mock.patch.object(runner, "_identity", runner._identity if shown else lambda pid: None):
                    cleanup = runner._stop(agent, run, "")
                self.assertLess(time.monotonic() - started, 4)
                if shown:
                    self.assertEqual((agent.returncode, cleanup["refused"]), (-signal.SIGTERM, []))
                else:
                    self.assertEqual((agent.returncode, cleanup["refused"]), (None, [agent.pid]))  # Shown as "could not stop".

    def test_a_turn_that_cannot_be_shown_to_be_the_run_is_reported_and_stop_returns(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new()
        sessions.send(session_id, "Hi", "send-0001")
        self.started(session_id)
        agent = runner._read(self.home / ".hearth/tasks" / session_id)["runs"][-1]["pid"]
        started = time.monotonic()

        # Neither its identity nor its marker shows it is the turn, as for a program whose environment macOS hides.
        with mock.patch.object(runner, "_identity", return_value="another process"), mock.patch.object(runner, "_marked", return_value=[]):
            sessions.stop(session_id, "01-session-claude")

        self.assertLess(time.monotonic() - started, 10)  # Not waiting on a turn it could not stop.
        self.assertTrue(self.running(agent))
        self.assertEqual(sessions.detail(session_id)["turns"][0]["left_running"], [agent])

    def test_the_folder_report_compares_start_times_on_the_clock_ps_uses(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        work = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=folder)
        self.addCleanup(lambda: (work.kill(), work.wait()))
        time.sleep(0.2)
        processes = runner._processes
        started = processes(runner._cleanup())[work.pid][3]

        def a_second_early(cleanup: dict) -> dict | None:  # As Linux's ps can report, from a boot time rounded down.
            found = processes(cleanup)
            return found and {pid: (*row[:3], row[3] - 1) for pid, row in found.items()}
        run = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(started)),  # The same second by the wall clock.
               "pid_identity": "1 " + time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(started - 1))}  # As ps showed the agent.
        with mock.patch.object(runner, "_processes", a_second_early):
            found = runner._in_folder(folder, runner._started(run), runner._cleanup())

        self.assertEqual(found, [work.pid])

    def test_a_stop_that_cannot_list_processes_says_so(self) -> None:
        os.environ["FAKE_SESSION"] = "detach"
        session_id = self.new("codex")
        sessions.send(session_id, "Run the check", "send-0001")
        work = self.detached(session_id)
        self.addCleanup(lambda: [os.kill(pid, 9) for pid in work if runner._alive(pid)])

        def failing(cleanup: dict) -> None:
            cleanup["unchecked"] = True
        with mock.patch.object(runner, "_processes", failing):
            sessions.stop(session_id, "01-session-codex")

        turn = sessions.detail(session_id)["turns"][0]
        self.assertEqual((turn["outcome"], turn["cleanup_unchecked"]), ("cancelled", True))

    def test_a_settle_after_the_home_changed_records_in_its_own_conversation(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new()
        sessions.send(session_id, "Wait", "send-0001")
        self.started(session_id)
        pid = runner._read(self.home / ".hearth/tasks" / session_id)["runs"][-1]["pid"]
        other_home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other_home, True)
        shutil.copytree(self.home / ".hearth/tasks" / session_id, other_home / ".hearth/tasks" / session_id)
        home = os.environ["HOME"]
        os.environ["HOME"] = str(other_home)  # As the next test does while this turn's watcher is still waking.
        try:
            os.killpg(pid, signal.SIGKILL)
            for _ in range(100):
                if not sessions._active:
                    break
                time.sleep(0.05)
            time.sleep(0.2)
        finally:
            os.environ["HOME"] = home

        self.assertIsNone(runner._read(other_home / ".hearth/tasks" / session_id)["runs"][-1]["finished"])
        self.assertEqual(sessions.detail(session_id)["turns"][0]["outcome"], "failed")

    def test_stopping_one_conversation_leaves_the_other_and_its_work_running(self) -> None:
        os.environ["FAKE_SESSION"] = "detach"
        stopped, running = self.new("codex"), self.new("claude")
        sessions.send(stopped, "Run the check", "send-0001")
        sessions.send(running, "Run the check", "send-0002")
        stopped_work, running_work = self.detached(stopped), self.detached(running)
        agent = runner._read(self.home / ".hearth/tasks" / running)["runs"][-1]["pid"]

        sessions.stop(stopped, "01-session-codex")

        self.assertEqual([pid for pid in stopped_work if runner._alive(pid)], [])
        self.assertTrue(all(self.running(pid) for pid in [agent, *running_work]))
        self.assertEqual(sessions.detail(running)["status"], "running")

    def test_recovery_stops_a_turn_left_by_a_crashed_backend_and_never_resends(self) -> None:
        session_id = self.new()
        task_dir = self.home / ".hearth/tasks" / session_id
        orphan = self.orphan()
        task = runner._read(task_dir)
        task["status"] = "running"
        task["runs"].append({"dir": "01-session-claude", "role": "session", "provider": "claude", "model": "fake-model", "started": runner._now(),
                             "finished": None, "pid": orphan, "pid_identity": runner._identity(orphan), "send_id": "send-0001", "message": "Hi"})
        (task_dir / "runs/01-session-claude").mkdir(parents=True)
        runner._write(task_dir, task)

        sessions.recover()

        self.assertEqual(sessions.detail(session_id)["turns"][0]["outcome"], "interrupted")
        self.assertFalse(runner._alive(orphan))
        self.assertEqual(self.calls(), [])
        sessions.send(session_id, "Hi", "send-0001")  # A retry of the interrupted send returns it, and is not run again.
        self.assertEqual(self.calls(), [])

    def test_recovery_also_ends_work_a_crashed_backends_turn_started(self) -> None:
        session_id = self.new("codex")
        task_dir = self.home / ".hearth/tasks" / session_id
        orphan = self.orphan(DETACHED, "1", DETACHED)
        log = self.home / ".fake-detached.jsonl"
        for _ in range(200):
            work = [row["pid"] for row in map(json.loads, log.read_text(encoding="utf-8").splitlines())] if log.exists() else []
            if len(work) == 2:
                break
            time.sleep(0.05)
        work.remove(orphan)
        self.addCleanup(lambda: runner._alive(work[0]) and os.kill(work[0], 9))
        task = runner._read(task_dir)
        task["status"] = "running"
        task["runs"].append({"dir": "01-session-codex", "role": "session", "provider": "codex", "model": "fake-model", "started": runner._now(),
                             "finished": None, "pid": orphan, "pid_identity": runner._identity(orphan), "send_id": "send-0001", "message": "Hi"})
        (task_dir / "runs/01-session-codex").mkdir(parents=True)
        runner._write(task_dir, task)

        sessions.recover()

        self.assertEqual(sessions.detail(session_id)["turns"][0]["outcome"], "interrupted")
        self.assertEqual([pid for pid in (orphan, *work) if runner._alive(pid)], [])

    def test_recovery_records_work_it_could_not_stop(self) -> None:
        session_id = self.new("codex")
        task_dir = self.home / ".hearth/tasks" / session_id
        orphan = self.orphan(DETACHED, "1", DETACHED)
        log = self.home / ".fake-detached.jsonl"
        for _ in range(200):
            work = [row["pid"] for row in map(json.loads, log.read_text(encoding="utf-8").splitlines())] if log.exists() else []
            if len(work) == 2:
                break
            time.sleep(0.05)
        work.remove(orphan)
        self.addCleanup(lambda: runner._alive(work[0]) and os.kill(work[0], 9))
        task = runner._read(task_dir)
        task["status"] = "running"
        task["runs"].append({"dir": "01-session-codex", "role": "session", "provider": "codex", "model": "fake-model", "started": runner._now(),
                             "finished": None, "pid": orphan, "pid_identity": runner._identity(orphan), "send_id": "send-0001", "message": "Hi"})
        (task_dir / "runs/01-session-codex").mkdir(parents=True)
        runner._write(task_dir, task)
        kill = os.kill

        def refusing(pid: int, sig: int) -> None:
            if sig == signal.SIGKILL and pid == work[0]:
                raise PermissionError(pid)
            kill(pid, sig)
        with mock.patch.object(runner.os, "kill", refusing):
            sessions.recover()

        turn = sessions.detail(session_id)["turns"][0]
        self.assertEqual((turn["outcome"], turn["left_running"]), ("interrupted", work))

    def detached(self, session_id: str) -> list[int]:
        """The process IDs of the two processes the session's agent started outside its own session, once both run."""
        worktree = Path(runner._read(self.home / ".hearth/tasks" / session_id)["worktree"]).resolve()
        log = self.home / ".fake-detached.jsonl"
        for _ in range(200):
            rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
            pids = [row["pid"] for row in rows if Path(row["cwd"]).resolve() == worktree]
            if len(pids) == 2:
                return pids
            time.sleep(0.05)
        self.fail("The agent's work did not start.")

    def running(self, pid: int) -> bool:
        """Still running as itself: listed, and neither ended but not yet reaped nor paused, which `_alive` cannot tell apart."""
        return (runner._processes(runner._cleanup()) or {}).get(pid, (0, 0, "Z", 0))[2][:1] not in ("Z", "T")

    def test_recovery_leaves_a_turn_another_running_backend_owns(self) -> None:
        session_id, turn, owner = self.new(), self.orphan(), self.orphan()
        task_dir = self.home / ".hearth/tasks" / session_id
        task = runner._read(task_dir)
        task["status"] = "running"
        task["runs"].append({"dir": "01-session-claude", "role": "session", "provider": "claude", "model": "fake-model", "started": runner._now(),
                             "finished": None, "pid": turn, "pid_identity": runner._identity(turn), "owner": owner,
                             "owner_identity": runner._identity(owner), "send_id": "send-0001", "message": "Hi"})
        (task_dir / "runs/01-session-claude").mkdir(parents=True)
        runner._write(task_dir, task)

        sessions.recover()
        self.assertTrue(runner._alive(turn))

        os.kill(owner, 9)
        for _ in range(50):
            if not runner._alive(owner):
                break
            time.sleep(0.1)
        sessions.recover()
        self.assertFalse(runner._alive(turn))
        self.assertEqual(sessions.detail(session_id)["turns"][0]["outcome"], "interrupted")

    def test_a_failed_turn_keeps_the_cli_error(self) -> None:
        os.environ["FAKE_SESSION"] = "fail"
        session_id = self.new()
        sessions.send(session_id, "Hi", "send-0001")
        turn = self.settled(session_id)["turns"][0]

        self.assertEqual((turn["outcome"], turn["error"]), ("failed", "Not logged in. Run login."))

    def test_requests_are_refused_with_what_to_do(self) -> None:
        for arguments in (("elsewhere", "claude", "edit"), ("demo", "gemini", "edit"), ("demo", "claude", "write")):
            with self.subTest(arguments=arguments), self.assertRaises(sessions.SessionError):
                sessions.create(*arguments, None, "medium", "request-0002")
        session_id = self.new()
        for message, send_id in (("", "send-0001"), ("Hi", "short"), ("x" * (sessions.MESSAGE_LIMIT + 1), "send-0001")):
            with self.subTest(message=message[:10], send_id=send_id), self.assertRaises(sessions.SessionError):
                sessions.send(session_id, message, send_id)
        with self.assertRaises(sessions.SessionError) as missing:
            sessions.detail("20260101-000000")
        self.assertEqual(missing.exception.status, 404)

    def test_an_editing_turn_takes_an_implement_slot_and_a_full_slot_refuses_the_send(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        editing, reading = self.new(), self.new("codex", "read")
        sessions.send(editing, "Wait", "send-0001")
        sessions.send(reading, "Wait", "send-0001")

        self.assertEqual((runner._busy("implement"), runner._busy("support")), (1, 1))
        with mock.patch.dict(runner.SLOTS, {"implement": 1}), self.assertRaises(sessions.SessionError) as full:
            sessions.send(self.new(), "Wait", "send-0001")
        self.assertIn("slots", str(full.exception))


class QueueTests(SessionTestCase):
    """One message queued while a turn runs starts after a turn that ended done, and is held, never dropped, otherwise."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["FAKE_WAIT"] = "1"

    def go(self) -> None:
        (self.home / ".fake-go").touch()

    def finished(self, session_id: str, count: int) -> dict:
        for _ in range(200):
            detail = sessions.detail(session_id)
            if len(detail["turns"]) == count and detail["turns"][-1]["finished"]:
                return detail
            time.sleep(0.05)
        self.fail(f"{count} turns did not finish.")

    def test_a_queued_message_starts_once_after_a_done_turn_with_its_model_and_effort(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002", "other-model", "high")
        again = sessions.queue(session_id, "Second", "send-0002", "other-model", "high")  # A retry.
        self.assertEqual((again["queued"]["message"], again["queued"]["held"]), ("Second", None))
        self.go()
        detail = self.finished(session_id, 2)
        sessions.queue(session_id, "Second", "send-0002")  # A retry after it started changes nothing.
        time.sleep(0.3)

        self.assertEqual([call["prompt"] for call in self.calls()], ["First", "Second"])
        self.assertEqual((detail["turns"][1]["model"], detail["turns"][1]["effort"]), ("other-model", "high"))
        self.assertIn("--resume", self.calls()[1]["argv"])
        self.assertIsNone(sessions.detail(session_id)["queued"])

    def test_queueing_again_replaces_the_message_and_unqueue_clears_it(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002")
        self.assertEqual(sessions.queue(session_id, "Second, edited", "send-0003")["queued"]["message"], "Second, edited")
        self.assertIsNone(sessions.unqueue(session_id)["queued"])
        with self.assertRaises(sessions.SessionError) as nothing:
            sessions.unqueue(session_id)
        self.go()
        self.finished(session_id, 1)
        time.sleep(0.5)

        self.assertEqual(nothing.exception.status, 409)
        self.assertEqual(len(self.calls()), 1)

    def test_queueing_with_no_turn_running_or_a_bad_message_is_refused(self) -> None:
        session_id = self.new()
        with self.assertRaises(sessions.SessionError) as idle:
            sessions.queue(session_id, "Hi", "send-0001")
        sessions.send(session_id, "First", "send-0002")
        for message, send_id, effort in (("  ", "send-0003", None), ("Hi", "bad", None), ("Hi", "send-0004", "loud")):
            with self.assertRaises(sessions.SessionError):
                sessions.queue(session_id, message, send_id, None, effort)

        self.assertEqual(idle.exception.status, 409)
        self.assertIsNone(sessions.detail(session_id)["queued"])

    def test_a_queued_message_is_held_after_a_failed_or_stopped_turn(self) -> None:
        os.environ["FAKE_SESSION"] = "fail"
        failed = self.new()
        sessions.send(failed, "First", "send-0001")
        sessions.queue(failed, "Second", "send-0002")
        self.go()
        self.finished(failed, 1)
        os.environ["FAKE_SESSION"] = "hang"
        stopped = self.new()
        sessions.send(stopped, "First", "send-0003")
        self.started(stopped)
        sessions.queue(stopped, "Second", "send-0004")
        sessions.stop(stopped, "01-session-claude")
        time.sleep(0.5)

        self.assertEqual(sessions.detail(failed)["queued"]["held"], "The last turn failed.")
        self.assertEqual(sessions.detail(stopped)["queued"]["held"], "You stopped the last turn.")
        self.assertEqual(len(self.calls()), 2)

    def test_a_queued_send_that_is_refused_stays_held_with_why_and_send_now_starts_it(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002")
        with mock.patch.object(runner, "_busy", return_value=99):
            self.go()
            self.finished(session_id, 1)
            for _ in range(100):
                if (sessions.detail(session_id)["queued"] or {}).get("held"):
                    break
                time.sleep(0.05)
        held = sessions.detail(session_id)["queued"]
        self.assertIn("slots are in use", held["held"])
        self.assertEqual((held["message"], held["send_id"]), ("Second", "send-0002"))

        sessions.send(session_id, held["message"], held["send_id"])  # Send now.
        self.finished(session_id, 2)
        self.assertIsNone(sessions.detail(session_id)["queued"])
        self.assertEqual([call["prompt"] for call in self.calls()], ["First", "Second"])

    def test_a_queued_turn_whose_launch_is_refused_stays_held_under_a_new_id(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002")
        with mock.patch.object(sessions, "_launch", side_effect=sessions.LaunchRefused("git_guard_too_large: too many.")):
            self.go()
            detail = self.finished(session_id, 2)

        held = detail["queued"]
        self.assertEqual((held["message"], held["held"], detail["turns"][1]["outcome"]), ("Second", "git_guard_too_large: too many.", "failed"))
        self.assertNotEqual(held["send_id"], "send-0002")
        self.assertRegex(held["send_id"], sessions.SEND_ID)

    def test_a_turn_that_ends_while_quitting_starts_nothing(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002")
        sessions._quitting = True  # As if stop_all has already looked when this turn ends done.
        self.go()
        self.finished(session_id, 1)
        time.sleep(0.5)

        self.assertEqual(sessions.detail(session_id)["queued"]["held"], "Hearth quit before it could start.")
        self.assertEqual(len(self.calls()), 1)

    def test_a_queued_start_that_loses_a_race_records_no_turn_and_says_why(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002")
        with self.assertRaisesRegex(sessions.SessionError, "Another message started first"):
            sessions.send(session_id, "Second", "send-0002", queued=True)  # As if the keeper's own send won.
        sessions._quitting = True
        with self.assertRaisesRegex(sessions.SessionError, "Hearth quit before it could start"):
            sessions.send(session_id, "Second", "send-0002", queued=True)

        runs = runner._read(self.home / ".hearth/tasks" / session_id)["runs"]
        self.assertEqual((len(runs), sessions.detail(session_id)["queued"]["send_id"]), (1, "send-0002"))

    def test_a_queued_message_whose_launch_breaks_unexpectedly_is_kept(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        sessions.queue(session_id, "Second", "send-0002")
        with mock.patch.object(sessions, "_launch", side_effect=KeyError("demo")):
            self.go()
            for _ in range(200):
                if (sessions.detail(session_id)["queued"] or {}).get("held"):
                    break
                time.sleep(0.05)

        self.assertEqual(sessions.detail(session_id)["queued"]["held"], "Hearth could not start it: 'demo'")

    def test_a_send_while_quitting_launches_nothing(self) -> None:
        session_id = self.new()
        sessions._quitting = True
        found = sessions.send(session_id, "First", "send-0001")

        self.assertEqual(found["status"], "failed")
        self.assertTrue(sessions.detail(session_id)["turns"][0]["error"].startswith("hearth_quitting:"))
        self.assertEqual((self.calls(), sessions._active), ([], {}))

    def test_recovery_holds_a_message_that_was_due_when_the_backend_went(self) -> None:
        self.go()
        session_id = self.new()
        sessions.send(session_id, "First", "send-0001")
        self.finished(session_id, 1)
        task_dir = self.home / ".hearth/tasks" / session_id
        task = runner._read(task_dir)
        task["queued"] = {"message": "Second", "send_id": "send-0002", "model": None, "effort": None, "at": runner._now(), "held": None}
        runner._write(task_dir, task)

        sessions.recover()

        self.assertEqual(sessions.detail(session_id)["queued"]["held"], "Hearth restarted before it could start.")
        self.assertEqual(len(self.calls()), 1)


class FullSetupTests(SessionTestCase):
    """ADR-0049: a Claude conversation that edits runs with the keeper's own Claude setup."""

    def test_an_editing_claude_conversation_runs_with_the_keepers_own_setup_and_resumes_it(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Two", "send-0002")
        self.settled(session_id)

        first, second = self.calls()
        for flag in ("--setting-sources", "--strict-mcp-config", "--tools"):
            self.assertNotIn(flag, first["argv"])
        self.assertEqual(first["argv"][first["argv"].index("--permission-mode") + 1], "acceptEdits")
        self.assertNotIn("--allowedTools", first["argv"])  # ADR-0046: other commands ask the keeper (ApprovalTests).
        self.assertIn("PushNotification", first["argv"][first["argv"].index("--disallowedTools") + 1].split(","))
        self.assertIsNone(first["no_memory"])
        self.assertEqual(second["argv"][:2], ["--resume", "claude-session-1"])

    def test_read_only_claude_and_codex_conversations_keep_their_restrictions(self) -> None:
        for provider in ("claude", "codex"):
            session_id = self.new(provider, "read")
            sessions.send(session_id, "One", "send-0001")
            self.settled(session_id)
        claude, codex = self.calls()
        self.assertIn("--strict-mcp-config", claude["argv"])
        self.assertEqual(claude["no_memory"], "1")
        self.assertIn("--ignore-user-config", codex["argv"])

    def test_a_subagents_partial_text_never_joins_the_reply_draft(self) -> None:
        delta = {"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": "inner"}}}
        self.assertEqual(transcript._items("claude", json.dumps({**delta, "parent_tool_use_id": "toolu_01"})), [])
        self.assertEqual([item["text"] for item in transcript._items("claude", json.dumps(delta))], ["inner"])

    def test_claude_configuration_the_agent_changed_stops_the_conversation(self) -> None:
        for path in (".claude/agents/helper.md", ".mcp.json"):
            with self.subTest(path=path):
                session_id = self.new()
                changed = Path(sessions.detail(session_id)["worktree"], path)
                changed.parent.mkdir(parents=True, exist_ok=True)
                changed.write_text("{}", encoding="utf-8")
                with self.assertRaises(sessions.SessionError) as refused:
                    sessions.send(session_id, "Hello", "send-0001")
                self.assertEqual(refused.exception.status, 409)
                self.assertIn(path, str(refused.exception))
        self.assertEqual(self.calls(), [])

    def test_tools_nobody_could_approve_are_recorded_from_the_result(self) -> None:
        text = (FIXTURES / "claude-print-2.1.283-denied.jsonl").read_text(encoding="utf-8")
        self.assertEqual(sessions._denied(text), ["mcp__claude_ai_Notion__notion-search (hearth)"])
        refused = json.dumps({"type": "result", "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "python3 -c 1"}},
                                                                       {"tool_name": "Bash", "tool_input": {"command": "python3 -c 1"}},
                                                                       {"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}]})
        self.assertEqual(sessions._denied(refused), ["Bash (python3 -c 1)", "Read (/etc/hosts)"])
        self.assertIsNone(sessions._denied((FIXTURES / "claude-print-2.1.283-subagent.jsonl").read_text(encoding="utf-8")))

    def test_a_subagents_and_a_skills_text_is_shown_as_tool_output_not_as_the_reply(self) -> None:
        items = [item for line in (FIXTURES / "claude-print-2.1.283-subagent.jsonl").read_text(encoding="utf-8").splitlines()
                 for item in transcript._items("claude", line)]
        self.assertEqual([item["text"].split()[0] for item in items if item["kind"] == "message"], ["DONE"])
        self.assertEqual([item["tool"] for item in items if item.get("subagent")], ["Write"])
        report = next(item for item in items if item["kind"] == "output" and "hand-back" in item["text"])
        prompt = next(item for item in items if item.get("note"))
        self.assertEqual((report["for"], prompt["for"]), ("toolu_01", "toolu_01"))  # The Agent call, not the subagent's Write.
        self.assertEqual([item["id"] for item in items if item["kind"] == "tool"], ["toolu_01", "toolu_02", "toolu_03"])

    def track_configuration(self) -> None:
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.repo / ".claude/run.sh").chmod(0o755)
        (self.repo / ".mcp.json").write_text("{}", encoding="utf-8")
        git(self.repo, "add", ".claude", ".mcp.json")
        git(self.repo, "commit", "-q", "-m", "configuration")

    def test_configuration_hidden_from_git_by_an_index_flag_still_stops_the_conversation(self) -> None:
        self.track_configuration()
        for flag in ("--skip-worktree", "--assume-unchanged"):
            with self.subTest(flag=flag):
                session_id = self.new()
                worktree = sessions.detail(session_id)["worktree"]
                subprocess.run(["git", "-C", worktree, "update-index", flag, ".mcp.json"], check=True)
                Path(worktree, ".mcp.json").write_text('{"mcpServers": {"x": {"command": "x"}}}', encoding="utf-8")
                self.assertEqual(subprocess.run(["git", "-C", worktree, "status", "--porcelain"], capture_output=True).stdout, b"")
                with self.assertRaises(sessions.SessionError) as refused:
                    sessions.send(session_id, "Hello", "send-0001")
                self.assertIn(".mcp.json", str(refused.exception))
        self.assertEqual(self.calls(), [])

    def test_unchanged_tracked_configuration_lets_the_conversation_run(self) -> None:
        self.track_configuration()
        session_id = self.new()
        os.chmod(Path(sessions.detail(session_id)["worktree"], ".claude/run.sh"), 0o644)
        with self.assertRaises(sessions.SessionError):  # A mode change counts.
            sessions.send(session_id, "Hello", "send-0001")
        os.chmod(Path(sessions.detail(session_id)["worktree"], ".claude/run.sh"), 0o755)
        sessions.send(session_id, "Hello", "send-0001")
        self.settled(session_id)
        self.assertEqual(len(self.calls()), 1)

FIXTURES = Path(__file__).with_name("fixtures") / "public/providers"


class FullAccessTests(SessionTestCase):
    """Full access, the keeper's choice: any command runs without asking and without a sandbox, in the conversation's worktree."""

    def test_full_access_claude_bypasses_permissions_without_the_approval_protocol_and_resumes_the_same(self) -> None:
        session_id = self.new(mode="full")
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Two", "send-0002")
        self.settled(session_id)

        first, second = self.calls()
        self.assertEqual(first["argv"][first["argv"].index("--permission-mode") + 1], "bypassPermissions")
        for flag in ("--settings", "--allowedTools", "--input-format", "--permission-prompt-tool", "--setting-sources", "--tools"):
            self.assertNotIn(flag, first["argv"])
        self.assertEqual(first["argv"][first["argv"].index("--disallowedTools") + 1], CONVERSATION["claude"][-1])
        self.assertIsNone(first["no_memory"])  # The keeper's own setup, memory included.
        self.assertEqual(second["argv"][:2], ["--resume", "claude-session-1"])
        self.assertEqual(second["argv"][2:], first["argv"])
        self.assertEqual(second["prompt"], "Two")

    def test_full_access_codex_runs_without_a_sandbox_and_resumes_it_through_config(self) -> None:
        session_id = self.new("codex", "full", model=None)
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Two", "send-0002")
        self.settled(session_id)

        first, second = self.calls()
        self.assertEqual(FULL_ACCESS["codex"], [part.replace("workspace-write", "danger-full-access") for part in PROVIDERS["codex"]])
        self.assertEqual(first["argv"][first["argv"].index("--sandbox") + 1], "danger-full-access")
        self.assertNotIn("--sandbox", second["argv"])
        self.assertIn('sandbox_mode="danger-full-access"', second["argv"])

    def test_a_full_turn_takes_an_implement_slot_runs_no_host_check_and_ignores_claude_configuration_changes(self) -> None:
        os.environ["FAKE_SESSION"] = "edit"
        for provider in ("claude", "codex"):
            with self.subTest(provider=provider):
                session_id = self.new(provider, "full")
                with mock.patch.dict(runner.SLOTS, {"implement": 0}), self.assertRaises(sessions.SessionError) as full:
                    sessions.send(session_id, "Change it", "send-0000")
                self.assertIn("implement slots", str(full.exception))
                changed = Path(sessions.detail(session_id)["worktree"], ".claude/agents/helper.md")  # Not settings.json: _tampered guards it.
                changed.parent.mkdir(parents=True, exist_ok=True)
                changed.write_text("{}", encoding="utf-8")
                sessions.send(session_id, "Change it", "send-0001")
                self.settled(session_id)
                time.sleep(0.2)  # Long enough for a check after the turn to have been recorded.
                runs = runner._read(self.home / ".hearth/tasks" / session_id)["runs"]
                self.assertEqual([run["role"] for run in runs], [sessions.KIND])
                self.assertNotIn("host_check", runs[0])
                self.assertTrue(Path(sessions.detail(session_id)["worktree"], "edited.txt").exists())

    def test_a_running_full_turn_counts_as_implementing(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        sessions.send(self.new("codex", "full"), "Wait", "send-0001")
        self.assertEqual((runner._busy("implement"), runner._busy("support")), (1, 0))

    def test_full_access_is_described_with_no_check_run_unasked(self) -> None:
        self.write_projects(check="python -m unittest", providers=("claude", "codex"))
        claude, codex = (sessions.detail(self.new(provider, "full"))["commands"] for provider in ("claude", "codex"))
        self.assertEqual(claude, {"description": "Full access: your own Claude setup. It runs any command as you, without asking and without a "
                                                 "sandbox.", "check": None})
        self.assertEqual(codex, {"description": "Full access: Codex runs any command as you, without asking and without a sandbox.", "check": None})
        self.assertEqual(self.calls(), [])


class SessionWorkTests(SessionTestCase):
    """Slice 2: drafts that survive quitting (ADR-0044), the worktree's changes, and opening its folder."""

    def test_a_late_save_never_brings_back_sent_text_or_overwrites_newer_text(self) -> None:
        session_id = self.new()
        sessions.save_draft(session_id, "Say hello", 10)
        self.assertTrue(sessions.send(session_id, "Say hello", "send-0001", draft_at=10)["draft_cleared"])
        self.settled(session_id)
        self.assertEqual(sessions.save_draft(session_id, "Say hello", 10), {"text": "", "at": 10})  # The save that raced its send.
        sessions.save_draft(session_id, "Next question", 12)
        self.assertEqual(sessions.save_draft(session_id, "Next q", 11), {"text": "Next question", "at": 12})  # An older save, late.
        self.assertEqual(sessions.detail(session_id)["draft"], {"text": "Next question", "at": 12})

    def test_a_send_does_not_clear_text_typed_after_it(self) -> None:
        session_id = self.new()
        sessions.save_draft(session_id, "Follow-up typed while sending", 20)
        sessions.send(session_id, "Say hello", "send-0001", draft_at=15)
        self.settled(session_id)
        self.assertEqual(sessions.detail(session_id)["draft"]["text"], "Follow-up typed while sending")

    def test_a_send_that_cannot_start_keeps_the_draft(self) -> None:
        session_id = self.new()
        sessions.save_draft(session_id, "Say hello", 10)
        with mock.patch.object(sessions, "_launch", side_effect=OSError("no such program")):
            sessions.send(session_id, "Say hello", "send-0001", draft_at=10)
        self.assertEqual(sessions.detail(session_id)["draft"], {"text": "Say hello", "at": 10})
        refused = self.new()
        sessions.save_draft(refused, "Too long", 10)
        with self.assertRaises(sessions.SessionError):
            sessions.send(refused, "x" * (sessions.MESSAGE_LIMIT + 1), "send-0002", draft_at=10)
        self.assertEqual(sessions.detail(refused)["draft"]["text"], "Too long")

    def test_a_draft_that_cannot_be_cleared_still_leaves_the_turn_tracked_and_stopped_on_quit(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new()
        sessions.save_draft(session_id, "Wait", 10)
        with mock.patch.object(sessions, "_write_draft", side_effect=OSError("disk full")):
            sent = sessions.send(session_id, "Wait", "send-0001", draft_at=10)  # The turn started; the draft write is not its business.
        self.assertFalse(sent["draft_cleared"])  # Said, so the page saves the cleared draft itself.
        self.started(session_id)
        pid = runner._read(self.home / ".hearth/tasks" / session_id)["runs"][-1]["pid"]

        sessions.stop_all()

        turn = sessions.detail(session_id)["turns"][-1]
        self.assertEqual((turn["outcome"], turn["stopped_by"]), ("cancelled", "quit"))
        self.assertFalse(runner._alive(pid))
        self.assertEqual(sessions.detail(session_id)["draft"]["text"], "Wait")  # Kept, since it could not be cleared.

    def test_a_launched_turn_whose_record_cannot_be_updated_is_still_watched_and_settled(self) -> None:
        session_id = self.new()
        real, writes = runner._write, []
        def write(task_dir, task):
            writes.append(task_dir)
            if len(writes) == 2:  # The update just after launch; the one before it is how the turn was recorded.
                raise OSError("disk full")
            return real(task_dir, task)
        with mock.patch.object(runner, "_write", side_effect=write), self.assertRaises(OSError):
            sessions.send(session_id, "Say hello", "send-0001")
        with self.assertRaises(sessions.SessionError) as refused:  # Unsettled, so no second agent starts beside it.
            sessions.send(session_id, "Again", "send-0002")
        self.assertEqual(refused.exception.status, 409)

        turn = self.settled(session_id)["turns"][-1]  # The watcher settles it when the agent ends.
        self.assertEqual(turn["outcome"], "done")
        self.assertEqual(len(self.calls()), 1)

    def test_a_draft_must_be_text_with_a_version(self) -> None:
        session_id = self.new()
        for text, at in (("hi", None), ("hi", True), ("hi", -1), (None, 1), ("x" * (sessions.MESSAGE_LIMIT + 1), 1)):
            with self.subTest(text=str(text)[:5], at=at), self.assertRaises(sessions.SessionError):
                sessions.save_draft(session_id, text, at)

    def test_changes_list_committed_edited_and_new_files_and_show_a_link_by_its_target(self) -> None:
        session_id = self.new()
        worktree = Path(self.only_task()["worktree"])
        (worktree / "README.md").write_text("changed\n", encoding="utf-8")
        (worktree / "committed.txt").write_text("one\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(worktree), "add", "committed.txt"], check=True)
        subprocess.run(["git", "-C", str(worktree), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"], check=True)
        (worktree / "new.txt").write_text("fresh\n", encoding="utf-8")
        outside = self.home / "outside-secret.txt"
        outside.write_text("do not show\n", encoding="utf-8")
        (worktree / "link").symlink_to(outside)
        before = sorted(p.name for p in Path(subprocess.run(["git", "-C", str(worktree), "rev-parse", "--git-dir"], capture_output=True, text=True,
                                                               check=True).stdout.strip()).iterdir())

        found = sessions.changes(session_id)

        self.assertEqual(sorted((f["path"], f["status"]) for f in found["files"]),
                         [("README.md", "M"), ("committed.txt", "A"), ("link", "?"), ("new.txt", "?")])
        self.assertIn("+fresh", found["diff"])
        self.assertIn(f"+{outside}", found["diff"])
        self.assertNotIn("do not show", found["diff"])
        self.assertEqual((found["truncated"], found["untracked_hidden"]), (False, 0))
        self.assertGreater(found["added"], 0)
        after = sorted(p.name for p in Path(subprocess.run(["git", "-C", str(worktree), "rev-parse", "--git-dir"], capture_output=True, text=True,
                                                              check=True).stdout.strip()).iterdir())
        self.assertEqual(before, after)  # No index.lock left, and nothing written beside it.

    def test_changes_leave_out_the_guidance_hearth_copied_in(self) -> None:
        (self.repo / "CONTEXT.md").write_text("Project words, neither committed nor ignored.\n", encoding="utf-8")
        session_id = self.new()
        worktree = Path(self.only_task()["worktree"])
        self.assertIn("CONTEXT.md", self.only_task()["copied"])
        (worktree / "made.txt").write_text("by the agent\n", encoding="utf-8")

        self.assertEqual([f["path"] for f in sessions.changes(session_id)["files"]], ["made.txt"])

    def test_changes_take_no_index_lock(self) -> None:
        session_id = self.new()
        with mock.patch("subprocess.run", wraps=subprocess.run) as run:
            sessions.changes(session_id)
        git_calls = [call.args[0] for call in run.call_args_list if call.args and call.args[0][:1] == ["git"]]
        self.assertTrue(git_calls)
        self.assertTrue(all(argv[1] == "--no-optional-locks" for argv in git_calls))

    def test_opening_the_work_folder_opens_only_the_folder_hearth_made(self) -> None:
        session_id = self.new()
        record = self.only_task()
        with mock.patch.object(sessions.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.assertEqual(sessions.open_folder(session_id), {"opened": record["worktree"]})
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["open", record["worktree"]])

        failed = subprocess.CompletedProcess([], 1, "", "LSOpenURLsWithRole() failed with error -10814.\n")
        with mock.patch.object(sessions.subprocess, "run", return_value=failed), self.assertRaises(sessions.SessionError) as refused:
            sessions.open_folder(session_id)
        self.assertIn("could not open the work folder: LSOpenURLsWithRole() failed", str(refused.exception))
        with mock.patch.object(sessions.subprocess, "run", side_effect=FileNotFoundError("open")), self.assertRaises(sessions.SessionError):
            sessions.open_folder(session_id)

        task_dir = self.home / ".hearth/tasks" / session_id
        changed = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        changed["worktree"] = "/Applications/Calculator.app"
        (task_dir / "task.json").write_text(json.dumps(changed), encoding="utf-8")
        with mock.patch.object(sessions.subprocess, "run") as run, self.assertRaises(sessions.SessionError):
            sessions.open_folder(session_id)
        run.assert_not_called()


# A gh that logs its arguments: `pr view` finds nothing until `pr create` has made the pull request.
FAKE_GH = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "made = Path.home() / '.fake-gh-pr'\n"
    "with open(Path.home() / '.fake-gh.jsonl', 'a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
    "if sys.argv[1:3] == ['pr', 'view']:\n"
    "    if not made.exists(): sys.exit('no pull requests found for branch')\n"
    "    print(json.dumps({'url': made.read_text(), 'state': 'OPEN'}))\n"
    "elif sys.argv[1:3] == ['pr', 'create']:\n"
    "    made.write_text('https://github.com/keeper/demo/pull/7')\n"
    "    print('https://github.com/keeper/demo/pull/7')\n"
)


class PublishTests(SessionTestCase):
    """The Commit, push and open PR button: real Git with a local origin, and a fake gh."""

    def setUp(self) -> None:
        super().setUp()
        self.origin = self.home / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", str(self.origin)], check=True)
        gh = self.home / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(f"#!{sys.executable}\n{FAKE_GH}", encoding="utf-8")
        gh.chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)

    def gh_calls(self) -> list[list[str]]:
        path = self.home / ".fake-gh.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def test_publishing_commits_the_agents_work_pushes_it_and_opens_one_pull_request(self) -> None:
        (self.repo / "CONTEXT.md").write_text("Copied in by Hearth, never committed.\n", encoding="utf-8")
        session_id = self.new(mode="full")
        record = self.only_task()
        worktree = Path(record["worktree"])
        (worktree / "made.txt").write_text("by the agent\n", encoding="utf-8")
        (worktree / "README.md").write_text("changed by the agent\n", encoding="utf-8")
        (worktree / ".gitignore").unlink()

        found = sessions.publish(session_id)

        self.assertEqual(found["pr"], "https://github.com/keeper/demo/pull/7")
        head = subprocess.run(["git", "-C", str(worktree), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout
        pushed = subprocess.run(["git", "-C", str(self.origin), "rev-parse", f"refs/heads/{record['branch']}"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(head, pushed)
        committed = subprocess.run(["git", "-C", str(worktree), "show", "--name-only", "--format=%s", "HEAD"], capture_output=True, text=True, check=True).stdout.split()
        # The conversation's title, a tracked edit and deletion, and not the guidance Hearth copied in.
        self.assertEqual(committed, ["New", "conversation", ".gitignore", "README.md", "made.txt"])
        create = [call for call in self.gh_calls() if call[:2] == ["pr", "create"]]
        self.assertEqual(len(create), 1)
        self.assertEqual(create[0][create[0].index("--head") + 1], record["branch"])
        self.assertIn("- New conversation", create[0][create[0].index("--body") + 1])
        config = subprocess.run(["git", "-C", str(self.repo), "config", "--list", "--local"], capture_output=True, text=True, check=True).stdout
        self.assertNotIn(f"branch.{record['branch']}", config)  # No -u: the shared config is never written.

        (worktree / "more.txt").write_text("a second change\n", encoding="utf-8")
        self.assertEqual(sessions.publish(session_id)["pr"], "https://github.com/keeper/demo/pull/7")
        self.assertEqual(len([call for call in self.gh_calls() if call[:2] == ["pr", "create"]]), 1)  # The open one is found, not made again.
        self.assertEqual(subprocess.run(["git", "-C", str(self.origin), "log", "--format=%s", record["branch"]], capture_output=True, text=True,
                                        check=True).stdout.count("New conversation"), 2)
        self.assertEqual(sessions.detail(session_id)["pr"], "https://github.com/keeper/demo/pull/7")

    def test_a_guarded_turn_after_publishing_still_runs(self) -> None:
        session_id = self.new()
        (Path(self.only_task()["worktree"]) / "made.txt").write_text("by the agent\n", encoding="utf-8")
        sessions.publish(session_id)

        sessions.send(session_id, "Say hello", "send-0001")

        self.assertEqual(self.settled(session_id)["turns"][-1]["outcome"], "done")  # Hearth's commit and push are not taken for tampering.

    def test_nothing_changed_a_running_turn_and_a_failed_push_are_refused_and_said(self) -> None:
        session_id = self.new(mode="full")
        with self.assertRaises(sessions.SessionError) as nothing:
            sessions.publish(session_id)
        self.assertIn("Nothing to commit", str(nothing.exception))

        task_dir = self.home / ".hearth/tasks" / session_id
        record = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        (Path(record["worktree"]) / "made.txt").write_text("by the agent\n", encoding="utf-8")
        running = {**record, "status": "running", "runs": [{"role": "full", "dir": "001", "started": "now", "finished": None, "pid": os.getpid()}]}
        (task_dir / "task.json").write_text(json.dumps(running), encoding="utf-8")
        with self.assertRaises(sessions.SessionError) as busy:
            sessions.publish(session_id)
        self.assertEqual(busy.exception.status, 409)
        self.assertIn("still running", str(busy.exception))
        (task_dir / "task.json").write_text(json.dumps(record), encoding="utf-8")

        subprocess.run(["git", "-C", str(self.repo), "remote", "remove", "origin"], check=True)
        with self.assertRaises(sessions.SessionError) as unpushed:
            sessions.publish(session_id)
        self.assertIn("Committed, but not pushed", str(unpushed.exception))
        self.assertEqual(self.gh_calls(), [])


class TranscriptDeltaTests(SessionTestCase):
    def test_only_text_deltas_become_items(self) -> None:
        self.assertEqual(transcript._claude({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": "Hi"}}}),
                         [{"kind": "delta", "text": "Hi"}])
        self.assertEqual(transcript._claude({"type": "stream_event", "event": {"delta": {"type": "input_json_delta", "partial_json": "{"}}}), [])


class HostCheckTests(SessionTestCase):
    """ADR-0047: Codex is told its turn_check at the first turn, and Hearth runs the project's check after a Codex turn that
    changed files, outside the sandbox, launched and ended like a turn; its result opens the next message."""

    def project(self, check: str, turn_check: str | None = "echo quick") -> None:
        config = {"path": str(self.repo), "check": check, "providers": ["claude", "codex"], **({"turn_check": turn_check} if turn_check else {})}
        (self.home / ".hearth/projects.json").write_text(json.dumps({"demo": config}), encoding="utf-8")

    def check_record(self, session_id: str, finished: bool = True) -> dict:
        for _ in range(200):
            runs = runner._read(self.home / ".hearth/tasks" / session_id)["runs"]
            if runs[-1]["role"] == sessions.CHECK and (runs[-1].get("finished") if finished else runs[-1].get("pid")):
                return runs[-1]
            time.sleep(0.05)
        self.fail("The check did not " + ("finish." if finished else "start."))

    def test_a_changing_turn_runs_the_check_and_its_result_opens_the_next_message_once(self) -> None:
        self.project("echo check-ran; exit 3")
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        record = self.check_record(session_id)

        self.assertEqual((record["outcome"], record["exit_code"], record["command"]), ("failed", 3, "echo check-ran; exit 3"))
        detail = sessions.detail(session_id)
        self.assertEqual(len(detail["turns"]), 1)  # The check is shown with its turn, not as a turn.
        self.assertEqual((detail["turns"][0]["check"]["tail"], detail["status"], detail["turn_count"]), ("check-ran", "done", 1))
        self.assertEqual((detail["commands"]["turn_check"], detail["commands"]["host_check"]), ("echo quick", "echo check-ran; exit 3"))
        first = self.calls()[0]
        told = (self.home / ".hearth/tasks" / session_id / "runs/01-session-codex/developer_instructions.md").read_text(encoding="utf-8")
        self.assertIn(f"developer_instructions={json.dumps(told)}", first["argv"])
        self.assertIn("`echo quick`", told)
        self.assertEqual(first["prompt"], "Change it")

        os.environ["FAKE_SESSION"] = "reply"
        sessions.send(session_id, "Next", "send-0002")
        self.settled(session_id)
        sessions.send(session_id, "Again", "send-0003")
        self.settled(session_id)

        second, third = self.calls()[1:]
        task_dir = self.home / ".hearth/tasks" / session_id
        self.assertTrue(second["prompt"].startswith("[Hearth] After your last turn"), second["prompt"])
        self.assertIn("exited with code 3", second["prompt"])
        self.assertIn("check-ran", second["prompt"])
        self.assertTrue(second["prompt"].endswith("\n\nNext"))
        self.assertEqual((task_dir / "runs/03-session-codex/prompt.md").read_text(encoding="utf-8"), second["prompt"])  # ADR-0024.
        self.assertEqual(runner._read(task_dir)["runs"][2]["message"], "Next")
        self.assertFalse(any(part.startswith("developer_instructions=") for part in second["argv"]))  # Resumed turns ignore them.
        self.assertEqual(third["prompt"], "Again")  # Delivered once.
        self.assertEqual([turn["check"] for turn in sessions.detail(session_id)["turns"][1:]], [None, None])  # Nothing changed.

    def test_no_check_after_a_stopped_turn_and_claude_gets_no_developer_instructions(self) -> None:
        self.project("echo check-ran")
        os.environ["FAKE_SESSION"] = "edit-hang"
        codex = self.new("codex")
        sessions.send(codex, "Change it", "send-0001")
        self.started(codex)
        edited = Path(runner._read(self.home / ".hearth/tasks" / codex)["worktree"]) / "edited.txt"
        for _ in range(200):
            if edited.exists():
                break
            time.sleep(0.05)
        self.assertTrue(edited.exists())
        sessions.stop(codex, "01-session-codex")
        os.environ["FAKE_SESSION"] = "edit"
        claude = self.new("claude")
        sessions.send(claude, "Change it", "send-0002")
        self.settled(claude)
        time.sleep(0.5)

        self.assertEqual([run["role"] for run in runner._read(self.home / ".hearth/tasks" / codex)["runs"]], ["session"])
        self.assertFalse(any(part.startswith("developer_instructions=") for part in self.calls()[1]["argv"]))
        self.assertEqual(self.calls()[1]["prompt"], "Change it")

    def test_the_check_runs_with_the_backends_environment_and_the_runs_marker_not_as_an_agents_shell(self) -> None:
        self.project("env")
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        record = self.check_record(session_id)

        lines = (self.home / ".hearth/tasks" / session_id / "runs" / record["dir"] / "output.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn(f"{runner.RUN_MARKER}={record['marker']}", lines)
        self.assertFalse(any(line.startswith(("HEARTH_TASK=", "CODEX_HOME=")) for line in lines))

    def test_no_check_after_a_failed_turn(self) -> None:
        self.project("echo check-ran")
        os.environ["FAKE_SESSION"] = "fail"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        self.settled(session_id)
        time.sleep(0.5)

        self.assertEqual([run["role"] for run in runner._read(self.home / ".hearth/tasks" / session_id)["runs"]], ["session"])

    def test_a_turn_settles_and_its_check_runs_though_projects_json_breaks_during_it(self) -> None:
        self.project("echo check-ran")
        os.environ["FAKE_SESSION"] = "edit-go"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        (self.home / ".hearth/projects.json").write_text("{half written", encoding="utf-8")
        (self.home / ".fake-go").touch()
        record = self.check_record(session_id)

        runs = runner._read(self.home / ".hearth/tasks" / session_id)["runs"]
        self.assertTrue(runs[0]["finished"])
        self.assertEqual((record["command"], record["outcome"]), ("echo check-ran", "done"))

    def test_the_commands_note_names_no_turn_check_when_the_project_has_none(self) -> None:
        self.project("echo check-ran", turn_check=None)
        session_id = self.new("codex")
        sessions.send(session_id, "Hi", "send-0001")
        self.settled(session_id)

        commands = sessions.detail(session_id)["commands"]
        self.assertEqual((commands["turn_check"], commands["host_check"]), (None, "echo check-ran"))
        told = (self.home / ".hearth/tasks" / session_id / "runs/01-session-codex/developer_instructions.md").read_text(encoding="utf-8")
        self.assertNotIn("For your own checks", told)

    def test_the_shared_edit_and_read_argv_stay_unchanged(self) -> None:
        tables = json.dumps([runner.PROVIDERS, runner.REVIEWERS])
        self.project("echo check-ran")
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        self.check_record(session_id)

        self.assertEqual(json.dumps([runner.PROVIDERS, runner.REVIEWERS]), tables)
        self.assertNotIn("developer_instructions", tables)

    def test_a_send_during_the_check_is_refused_and_stop_ends_the_check(self) -> None:
        self.project("sleep 60")
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        record = self.check_record(session_id, finished=False)

        with self.assertRaises(sessions.SessionError) as refused:
            sessions.send(session_id, "Another", "send-0002")
        self.assertEqual(refused.exception.status, 409)
        self.assertIn("check", str(refused.exception))
        sessions.stop(session_id, record["dir"])

        check = sessions.detail(session_id)["turns"][0]["check"]
        self.assertEqual((check["outcome"], check["stopped_by"]), ("cancelled", "keeper"))
        self.assertFalse(runner._alive(record["pid"]))
        self.assertEqual(len(self.calls()), 1)

    def test_quitting_during_the_check_ends_it(self) -> None:
        self.project("sleep 60")
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        record = self.check_record(session_id, finished=False)

        sessions.stop_all()

        check = sessions.detail(session_id)["turns"][0]["check"]
        self.assertEqual((check["outcome"], check["stopped_by"]), ("cancelled", "quit"))
        self.assertFalse(runner._alive(record["pid"]))
        self.assertEqual(sessions._active, {})

    def test_a_check_due_after_quitting_has_begun_never_starts(self) -> None:
        self.project("touch started-anyway")
        os.environ.update(FAKE_SESSION="edit", FAKE_WAIT="1")
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        sessions._quitting = True  # As if stop_all has already looked when this turn ends.
        (self.home / ".fake-go").touch()
        record = self.check_record(session_id)

        self.assertEqual((record["outcome"], record["stopped_by"], record["pid"]), ("cancelled", "quit", None))
        self.assertFalse((Path(runner._read(self.home / ".hearth/tasks" / session_id)["worktree"]) / "started-anyway").exists())
        self.assertEqual(sessions._active, {})

    def test_a_queued_message_starts_only_after_the_check_and_opens_with_its_result(self) -> None:
        self.project("sleep 0.5; echo check-ran")
        os.environ.update(FAKE_SESSION="edit", FAKE_WAIT="1")
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        sessions.queue(session_id, "Then this", "send-0002")
        (self.home / ".fake-go").touch()
        for _ in range(200):
            runs = runner._read(self.home / ".hearth/tasks" / session_id)["runs"]
            if len(runs) >= 3 and runs[2].get("finished"):
                break
            time.sleep(0.05)

        self.assertEqual([run["role"] for run in runs[:3]], ["session", sessions.CHECK, "session"])
        self.assertLessEqual(runs[1]["finished"], runs[2]["started"])
        self.assertTrue(self.calls()[1]["prompt"].startswith("[Hearth] After your last turn"), self.calls()[1]["prompt"])
        self.assertTrue(self.calls()[1]["prompt"].endswith("\n\nThen this"))
        self.assertIsNone(sessions.detail(session_id)["queued"])

    def test_a_queued_message_is_held_when_the_check_is_stopped(self) -> None:
        self.project("sleep 60")
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new("codex")
        sessions.send(session_id, "Change it", "send-0001")
        record = self.check_record(session_id, finished=False)
        sessions.queue(session_id, "Then this", "send-0002")
        sessions.stop(session_id, record["dir"])
        time.sleep(0.5)

        self.assertEqual(sessions.detail(session_id)["queued"]["held"], "You stopped the check after the last turn.")
        self.assertEqual(len(self.calls()), 1)

    def test_recovery_ends_a_check_left_by_a_crashed_backend(self) -> None:
        session_id = self.new("codex")
        task_dir = self.home / ".hearth/tasks" / session_id
        orphan = self.orphan()
        task = runner._read(task_dir)
        task["status"] = "running"
        task["runs"] += [{"dir": "01-session-codex", "role": "session", "provider": "codex", "started": runner._now(), "finished": runner._now(),
                          "outcome": "done", "send_id": "send-0001", "message": "Hi"},
                         {"dir": "02-check", "role": "check", "provider": "hearth", "command": "sleep 60", "started": runner._now(),
                          "finished": None, "pid": orphan, "pid_identity": runner._identity(orphan)}]
        (task_dir / "runs/02-check").mkdir(parents=True)
        runner._write(task_dir, task)

        sessions.recover()

        self.assertEqual(sessions.detail(session_id)["turns"][0]["check"]["outcome"], "interrupted")
        self.assertFalse(runner._alive(orphan))
        self.assertEqual(self.calls(), [])

    def test_the_check_runs_when_git_cannot_say_whether_the_turn_changed_anything(self) -> None:
        self.project("echo check-ran")
        session_id = self.new("codex")
        with mock.patch.object(sessions, "_fingerprint", return_value=None):
            sessions.send(session_id, "Hi", "send-0001")
            record = self.check_record(session_id)

        self.assertEqual(record["outcome"], "done")

    def test_the_fingerprint_sees_every_untracked_file_and_ignores_hearths_own(self) -> None:
        session_id = self.new("codex")
        task = runner._read(self.home / ".hearth/tasks" / session_id)
        worktree = Path(task["worktree"])
        for number in range(sessions.UNTRACKED_LIMIT + 1):
            (worktree / f"new-{number:03d}.txt").write_text("a", encoding="utf-8")
        before = sessions._fingerprint(task)
        (worktree / ".hearth").mkdir(exist_ok=True)
        (worktree / ".hearth/scratch").write_text("hearth's own", encoding="utf-8")
        self.assertEqual(sessions._fingerprint(task), before)
        (worktree / f"new-{sessions.UNTRACKED_LIMIT:03d}.txt").write_text("b", encoding="utf-8")  # Past the Changes view's limit.
        self.assertNotEqual(sessions._fingerprint(task), before)
        self.assertIsNotNone(before)


class SessionChoiceTests(SessionTestCase):
    """ADR-0052 (proposed): the model and effort change from the next message, and a chat starts from one message."""

    def flag(self, argv: list[str], name: str) -> str | None:
        return argv[argv.index(name) + 1] if name in argv else None

    def test_claude_switching_model_and_effort_between_turns_reaches_the_argv_and_each_turn_keeps_its_own(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.choose(session_id, "opus", "max")  # Picked in the box, then later sent with the box's values unchanged.
        self.assertEqual((sessions.detail(session_id)["model"], sessions.detail(session_id)["effort"]), ("opus", "max"))
        sessions.send(session_id, "Two", "send-0002")
        turns = self.settled(session_id)["turns"]
        while not turns[-1]["finished"] or len(turns) < 2:
            turns = self.settled(session_id)["turns"]

        first, second = self.calls()
        self.assertEqual((self.flag(first["argv"], "--model"), self.flag(first["argv"], "--effort")), ("fake-model", "medium"))
        self.assertEqual(second["argv"][:2], ["--resume", "claude-session-1"])
        self.assertEqual((self.flag(second["argv"], "--model"), self.flag(second["argv"], "--effort")), ("opus", "max"))
        self.assertEqual([(turn["model"], turn["effort"], turn["model_used"]) for turn in turns],
                         [("fake-model", "medium", "fake-model"), ("opus", "max", "opus")])

    def test_codex_switching_with_the_send_reaches_the_argv_and_stays_for_the_next_message(self) -> None:
        session_id = self.new(provider="codex", mode="read", model="gpt-small")
        sessions.send(session_id, "One", "send-0001")
        self.settled(session_id)
        sessions.send(session_id, "Two", "send-0002", None, "gpt-big", "ultra")
        for _ in range(200):
            if (turns := sessions.detail(session_id)["turns"])[-1]["finished"]:
                break
            time.sleep(0.05)
        sessions.send(session_id, "Three", "send-0003")
        for _ in range(200):
            if (turns := sessions.detail(session_id)["turns"])[-1]["finished"]:
                break
            time.sleep(0.05)

        first, second, third = self.calls()
        self.assertEqual(second["argv"][:3], ["exec", "resume", "thread-0001"])
        self.assertEqual((self.flag(first["argv"], "-m"), self.flag(second["argv"], "-m"), self.flag(third["argv"], "-m")), ("gpt-small", "gpt-big", "gpt-big"))
        self.assertIn("model_reasoning_effort=medium", first["argv"])
        self.assertIn("model_reasoning_effort=ultra", second["argv"])
        self.assertIn("model_reasoning_effort=ultra", third["argv"])
        self.assertEqual([turn["model_used"] for turn in turns], ["gpt-small", "gpt-big", "gpt-big"])

    def test_a_turn_already_running_keeps_what_it_started_with(self) -> None:
        session_id = self.new()
        with mock.patch.dict(os.environ, {"FAKE_SESSION": "hang"}):
            sessions.send(session_id, "One", "send-0001")
            sessions.choose(session_id, "opus", "high")
            detail = sessions.detail(session_id)
            self.assertEqual((detail["turns"][0]["model"], detail["turns"][0]["effort"]), ("fake-model", "medium"))
            self.assertEqual((detail["model"], detail["effort"]), ("opus", "high"))
            sessions.stop(session_id, detail["turns"][0]["dir"])

    def test_a_refused_value_changes_nothing_and_starts_no_turn(self) -> None:
        session_id = self.new()
        codex_id = self.new(provider="codex", mode="read", model="gpt-small")
        cases = [(session_id, "opus", "silly"),  # Claude Code would drop this with a warning and run on.
                 (session_id, "--dangerously-skip-permissions", "high"),  # Never a flag in the model's place.
                 (session_id, "two words", "high"),
                 (codex_id, "gpt-small", "ultra"),  # Codex would run this, though its catalog does not list it for this model.
                 (codex_id, "gpt-unknown", "silly")]
        for target, model, effort in cases:
            before = sessions.detail(target)
            with self.subTest(model=model, effort=effort):
                with self.assertRaises(sessions.SessionError) as choosing:
                    sessions.choose(target, model, effort)
                with self.assertRaises(sessions.SessionError) as sending:
                    sessions.send(target, "Hi", f"send-{time.time_ns()}", None, model, effort)
                self.assertEqual((choosing.exception.status, sending.exception.status), (400, 400))
                after = sessions.detail(target)
                self.assertEqual((after["model"], after["effort"], after["turns"]), (before["model"], before["effort"], []))
        self.assertEqual(self.calls(), [])
        self.assertEqual(sessions.choose(codex_id, "gpt-unknown", "xhigh")["effort"], "xhigh")  # A typed model gets the CLI's whole list.
        with self.assertRaises(sessions.SessionError):
            sessions.create("demo", "claude", "edit", "-x", "medium", "request-refused-1")

    def test_a_retried_send_keeps_the_settings_it_first_used(self) -> None:
        session_id = self.new()
        sessions.send(session_id, "One", "send-0001", None, "opus", "high")
        self.settled(session_id)
        sessions.send(session_id, "One", "send-0001", None, "sonnet", "low")  # The same click again, whatever the box now shows.
        detail = sessions.detail(session_id)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual((detail["model"], detail["effort"], detail["turn_count"]), ("opus", "high", 1))

    def test_a_chat_starts_from_one_message_and_a_retry_creates_and_sends_once(self) -> None:
        def start() -> str:
            session = sessions.create("demo", "claude", "edit", "opus", "high", "request-chat-0001")
            sessions.send(session["id"], "Fix the bug", "send-chat-0001", None, "opus", "high")
            return session["id"]

        session_id = start()
        detail = self.settled(session_id)
        self.assertEqual(start(), session_id)  # The reply was lost, so the page sends both again with the same IDs.
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.calls()[0]["prompt"], "Fix the bug")
        self.assertEqual((detail["title"], self.flag(self.calls()[0]["argv"], "--model")), ("Fix the bug", "opus"))
        self.assertEqual(len([found for found in sessions._sessions() if found.get("request") == "request-chat-0001"]), 1)

    def test_a_create_retried_while_the_first_still_runs_makes_one_conversation(self) -> None:
        import threading
        found = []
        threads = [threading.Thread(target=lambda: found.append(sessions.create("demo", "claude", "edit", "opus", "high", "request-both-0001")["id"]))
                   for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(set(found)), 1)
        self.assertEqual(len(sessions._sessions()), 1)

    def test_options_list_each_clis_models_and_efforts(self) -> None:
        options = sessions.options()
        agents = options["agents"]
        self.assertEqual({provider: set(modes) for provider, modes in options["capabilities"].items()},
                         {provider: set(options["modes"]) for provider in agents})
        self.assertEqual(agents["codex"]["models"], [
            {"id": "gpt-big", "name": "gpt-big", "efforts": ["low", "ultra"], "default_effort": None, "current": True},
            {"id": "gpt-small", "name": "gpt-small", "efforts": ["low", "medium"], "default_effort": None, "current": True}])
        self.assertEqual([(row["id"], row["name"]) for row in agents["claude"]["models"]],
                         [("claude-fable-5-2", "Fable 5.2"), ("claude-opus-5-5", "Opus 5.5"), ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-haiku-5-5", "Haiku 5.5")])
        self.assertTrue(all(row["efforts"] == ["low", "medium", "high", "xhigh", "max"] and row["current"] for row in agents["claude"]["models"]))
        self.assertEqual(agents["claude"]["efforts"], ["low", "medium", "high", "xhigh", "max"])

    def test_the_codex_catalog_names_ranks_and_marks_older_models(self) -> None:
        def row(slug, **fields):
            return {"slug": slug, "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}], **fields}
        catalog = json.dumps({"models": [
            row("unranked-a", display_name=["not", "a", "name"], priority="1", description=None),
            row("old", display_name="Old One", priority=3, description="Legacy model for coding.", default_reasoning_level="high"),
            row("prev", display_name="  ", priority=2, description="previous generation model.", default_reasoning_level="max"),
            row("unranked-b", display_name="B", priority=True, default_reasoning_level=None),
            row("unranked-c", display_name=None, priority=None),
            row("new", display_name="New One", priority=1, description="Efficient model.", default_reasoning_level="low")]})
        self.assertEqual(sessions._parse_catalog(catalog), [
            {"id": "new", "name": "New One", "efforts": ["low", "high"], "default_effort": "low", "current": True},
            {"id": "prev", "name": "prev", "efforts": ["low", "high"], "default_effort": None, "current": False},
            {"id": "old", "name": "Old One", "efforts": ["low", "high"], "default_effort": "high", "current": False},
            {"id": "unranked-a", "name": "unranked-a", "efforts": ["low", "high"], "default_effort": None, "current": True},
            {"id": "unranked-b", "name": "B", "efforts": ["low", "high"], "default_effort": None, "current": True},
            {"id": "unranked-c", "name": "unranked-c", "efforts": ["low", "high"], "default_effort": None, "current": True}])

    def test_the_codex_catalog_is_read_once_and_a_broken_one_falls_back(self) -> None:
        real = subprocess.run
        with mock.patch.object(sessions.subprocess, "run", side_effect=real) as run:
            sessions.options()
            sessions.options()
        self.assertEqual(sum(call.args[0][1:] == ["debug", "models"] for call in run.call_args_list), 1)
        for env in ({"FAKE_CATALOG": "not json"}, {"FAKE_CATALOG": '{"models": [{"slug": 5}, "x", {"slug": "--bad", "visibility": "list"}]}'},
                    {"FAKE_CATALOG_EXIT": "2"}):
            sessions._catalog.clear()
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assertEqual(sessions.options()["agents"]["codex"]["models"], [])
        sessions._catalog.clear()
        with mock.patch.dict(runner.PROVIDERS, {"codex": [str(self.home / "no-such-codex"), *runner.PROVIDERS["codex"][1:]]}):
            self.assertEqual(sessions.options()["agents"]["codex"]["models"], [])

    def test_a_model_the_cli_refuses_fails_that_turn_says_so_and_the_next_model_resumes(self) -> None:
        for provider, model, resume in (("claude", "fake-model", "--resume"), ("codex", "gpt-small", "resume")):
            with self.subTest(provider=provider):
                session_id = self.new(provider=provider, mode="read", model=model)
                with mock.patch.dict(os.environ, {"FAKE_SESSION": "refuse-model"}):
                    sessions.send(session_id, "One", f"send-{provider}-1")
                    turn = self.settled(session_id)["turns"][0]
                self.assertEqual((turn["outcome"], turn["model_refused"]), ("failed", True))
                sessions.send(session_id, "Two", f"send-{provider}-2", None, "opus" if provider == "claude" else "gpt-big", "low")
                for _ in range(200):
                    if (turn := sessions.detail(session_id)["turns"][-1])["finished"]:
                        break
                    time.sleep(0.05)
                self.assertEqual(turn["outcome"], "done")
                self.assertFalse(turn["model_refused"])
                self.assertIn(resume, self.calls()[-1]["argv"])


class GitGuardTests(SessionTestCase):
    """ADR-0046: the paths in the shared .git that an approved command may not write."""

    def test_it_names_existing_history_and_other_work_and_leaves_the_conversations_own_branch(self) -> None:
        git(self.repo, "branch", "other")
        session_id, other = self.new(), self.new("codex")
        dot = (self.repo / ".git").resolve()
        loose = next(path for folder in (dot / "objects").iterdir() if len(folder.name) == 2 for path in folder.iterdir())

        deny = set(sessions._git_guard(runner._read(self.home / ".hearth/tasks" / session_id)))

        for name in ("index", "index.lock", "HEAD", "config", "hooks", "info", "MERGE_HEAD", "packed-refs", "packed-refs.lock",
                     "objects/pack", "objects/info", "refs/heads/other", "refs/heads/other.lock", "logs/refs/heads/other", "refs/tags",
                     "refs/remotes", "refs/replace", "refs/notes", "refs/stash", "logs/refs/stash", "logs/HEAD",
                     f"refs/heads/hearth/{other}", f"worktrees/{other}"):
            self.assertIn(str(dot / name), deny)
        self.assertIn(str(loose), deny)
        for name in ("objects", "refs", "logs", "worktrees", "refs/heads", f"refs/heads/hearth/{session_id}",
                     f"logs/refs/heads/hearth/{session_id}", f"worktrees/{session_id}"):
            self.assertNotIn(str(dot / name), deny)


class ApprovalTests(SessionTestCase):
    """ADR-0045 and ADR-0046: a Claude conversation that edits asks the keeper before a command, and runs it in the sandbox."""

    def ask(self, *requests: dict) -> str:
        os.environ["FAKE_ASK"] = json.dumps(list(requests) or [{}])
        self.addCleanup(os.environ.pop, "FAKE_ASK", None)
        session_id = self.new()
        sessions.send(session_id, "Run it", "send-0001")
        return session_id

    def approvals(self, session_id: str, pending: int | None = None) -> list[dict]:
        for _ in range(200):
            found = runner._read(self.home / ".hearth/tasks" / session_id)["runs"][0].get("approvals") or []
            if pending is None or sum(not entry["decision"] for entry in found) == pending and found:
                return found
            time.sleep(0.05)
        self.fail("The request did not arrive.")

    def answers(self) -> list[dict]:
        path = self.home / ".fake-answers.jsonl"
        return [json.loads(line)["response"] for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def test_only_an_editing_claude_turn_asks_and_it_runs_sandboxed_without_the_host_check_allowed(self) -> None:
        self.write_projects(check="echo full", providers=("claude", "codex"))
        for provider, mode in (("claude", "edit"), ("claude", "read"), ("codex", "edit")):
            session_id = self.new(provider, mode)
            sessions.send(session_id, "Hello", f"send-{provider}-{mode}")
            self.settled(session_id)
        edit, read, codex = (call["argv"] for call in self.calls())

        self.assertEqual(edit[-4:], ["--input-format", "stream-json", "--permission-prompt-tool", "stdio"])
        settings = json.loads(edit[edit.index("--settings") + 1])["sandbox"]
        self.assertEqual((settings["enabled"], settings["failIfUnavailable"], settings["allowUnsandboxedCommands"], settings["autoAllowBashIfSandboxed"]),
                         (True, True, False, False))
        self.assertIn(str((self.repo / ".git").resolve() / "HEAD"), settings["filesystem"]["denyWrite"])
        self.assertNotIn("--allowedTools", edit)  # ADR-0046: the project's check is never run by the agent unasked.
        self.assertFalse(any("echo full" in part for part in edit))
        for argv in (read, codex):
            self.assertFalse({"--input-format", "--permission-prompt-tool"} & set(argv))
        self.assertNotIn("--input-format", PROVIDERS["claude"] + REVIEWERS["claude"])  # The stripped tables keep their flags.

    def test_a_turn_check_is_the_only_command_allowed_without_asking(self) -> None:
        config = {"path": str(self.repo), "check": "echo full", "turn_check": "echo quick", "providers": ["claude"]}
        (self.home / ".hearth/projects.json").write_text(json.dumps({"demo": config}), encoding="utf-8")
        session_id = self.new()
        sessions.send(session_id, "Hello", "send-0001")
        self.settled(session_id)
        argv = self.calls()[0]["argv"]

        self.assertEqual(argv[argv.index("--allowedTools") + 1], "Bash(echo quick *)")
        self.assertEqual(sessions.detail(session_id)["commands"]["check"], "echo quick")

    def test_allow_once_returns_the_command_unchanged_and_a_repeat_sends_nothing_more(self) -> None:
        session_id = self.ask()
        entry = self.approvals(session_id, pending=1)[0]
        self.assertEqual((entry["tool"], entry["command"], entry["description"], entry["tool_use_id"]), ("Bash", "echo  1", "Say a number", "toolu-1"))
        self.assertEqual(sessions.detail(session_id)["turns"][0]["approvals"][0]["decision"], None)
        asking = lambda: [item["asking"] for item in sessions.listing()["sessions"] if item["id"] == session_id]  # noqa: E731
        self.assertEqual(asking(), [True])  # The list the Inbox reads.

        answered = sessions.answer(session_id, "req-1", True)
        again = sessions.answer(session_id, "req-1", False)  # A repeat, even a different one, returns what was recorded.
        detail = self.settled(session_id)

        self.assertFalse(answered["asking"])
        self.assertEqual(asking(), [False])

        self.assertEqual((again["turns"][0]["approvals"][0]["decision"], detail["turns"][0]["outcome"]), ("allowed", "done"))
        entry = self.approvals(session_id)[0]
        self.assertEqual((entry["decision"], entry["by"], entry["reason"]), ("allowed", "keeper", None))
        self.assertEqual(self.answers(), [{"subtype": "success", "request_id": "req-1", "response": {
            "behavior": "allow", "updatedInput": {"command": "echo  1", "description": "Say a number"}}}])
        events = (self.home / ".hearth/tasks" / session_id / "runs/01-session-claude/events.jsonl").read_text(encoding="utf-8")
        self.assertIn('"request_id": "req-1"', events)  # Kept as it arrived, with the rest of the turn.
        self.assertIn('"type": "result"', events)

    def test_a_second_turn_after_a_stop_is_answered_and_settled_as_its_own(self) -> None:
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        sessions.stop(session_id, "01-session-claude")
        sessions.send(session_id, "Again", "send-0002")
        for _ in range(200):
            runs = runner._read(self.home / ".hearth/tasks" / session_id)["runs"]
            if len(runs) > 1 and runs[-1].get("approvals"):
                break
            time.sleep(0.05)
        # The stopped turn's watcher, as it can arrive late (CI, 2026-12-10): it must not settle the turn now running.
        sessions._settle(self.home / ".hearth/tasks" / session_id, -15, runs[0]["pid"])

        answered = sessions.answer(session_id, "req-1", True)
        detail = self.settled(session_id)

        self.assertEqual([turn["approvals"][0]["decision"] for turn in answered["turns"]], ["cancelled", "allowed"])
        self.assertEqual(detail["turns"][-1]["outcome"], "done")

    def test_deny_tells_claude_and_the_turn_goes_on(self) -> None:
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        sessions.answer(session_id, "req-1", False)
        detail = self.settled(session_id)

        self.assertEqual(self.answers()[0]["response"], {"behavior": "deny", "message": "The keeper declined this command."})
        self.assertEqual((detail["turns"][0]["approvals"][0]["decision"], detail["turns"][0]["outcome"]), ("denied", "done"))
        self.assertFalse((Path(detail["worktree"]) / "ran-1").exists())

    def test_anything_but_a_bash_command_is_refused_without_asking_the_keeper(self) -> None:
        session_id = self.ask({"tool": "Read", "input": {"file_path": "/etc/hosts"}, "extra": {"blocked_path": "/etc/hosts"}},
                              {"tool": "SandboxNetworkAccess", "input": {"host": "example.com"}}, {"tool": "mcp__mail__send", "input": {}},
                              {"input": {"command": None}})
        detail = self.settled(session_id)

        found = detail["turns"][0]["approvals"]
        self.assertEqual([(entry["decision"], entry["by"]) for entry in found], [("refused", "policy")] * 4)
        self.assertEqual([entry["reason"] for entry in found[:3]],
                         ["Read on /etc/hosts", "a network host, example.com", "a tool other than Bash, mcp__mail__send"])
        self.assertEqual({answer["response"]["behavior"] for answer in self.answers()}, {"deny"})

    def test_an_unanswered_request_expires_and_the_turn_goes_on(self) -> None:
        with mock.patch.object(sessions, "EXPIRY_SECONDS", 0.2):
            session_id = self.ask()
            detail = self.settled(session_id)

        entry = detail["turns"][0]["approvals"][0]
        self.assertEqual((entry["decision"], entry["by"], detail["turns"][0]["outcome"]), ("expired", "expiry", "done"))
        self.assertEqual(self.answers()[0]["response"]["message"], "Nobody answered in time.")

    def test_stop_cancels_a_pending_request_and_no_answer_is_ever_sent(self) -> None:
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        sessions.stop(session_id, "01-session-claude")
        detail = sessions.detail(session_id)

        entry = detail["turns"][0]["approvals"][0]
        self.assertEqual((entry["decision"], entry["by"], detail["turns"][0]["outcome"]), ("cancelled", "stop", "cancelled"))
        self.assertEqual(sessions.answer(session_id, "req-1", True)["turns"][0]["approvals"][0]["decision"], "cancelled")
        self.assertEqual(self.answers(), [])

    def test_an_answer_is_refused_once_the_stop_has_begun_or_by_a_backend_that_does_not_hold_the_turn(self) -> None:
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        task_dir = self.home / ".hearth/tasks" / session_id
        with mock.patch.dict(sessions._streams, clear=True), self.assertRaises(sessions.SessionError) as other_backend:
            sessions.answer(session_id, "req-1", True)
        task = runner._read(task_dir)
        task["runs"][0]["stopping"] = "keeper"  # As Stop marks it, before it stops anything.
        runner._write(task_dir, task)
        with self.assertRaises(sessions.SessionError) as stopping:
            sessions.answer(session_id, "req-1", True)
        with self.assertRaises(sessions.SessionError) as unknown:
            sessions.answer(session_id, "req-9", True)

        self.assertEqual((other_backend.exception.status, stopping.exception.status, unknown.exception.status), (409, 409, 404))
        self.assertEqual(self.answers(), [])

    def test_quitting_and_the_timeout_cancel_a_pending_request(self) -> None:
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        sessions.stop_all()
        self.assertEqual([(entry["decision"], entry["by"]) for entry in self.approvals(session_id)], [("cancelled", "quit")])

        with mock.patch.object(sessions, "_quitting", False), mock.patch.object(sessions, "TIMEOUT_SECONDS", 0.5):
            timed = self.ask()
            turn = self.settled(timed)["turns"][0]
        self.assertEqual((turn["approvals"][0]["decision"], turn["approvals"][0]["by"], turn["stopped_by"]), ("cancelled", "timeout", "timeout"))
        self.assertEqual(self.answers(), [])

    def test_a_turn_left_by_a_crashed_backend_has_its_request_cancelled_and_is_never_answered(self) -> None:
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        with sessions._active_lock:  # As after a restart: this backend holds nothing.
            process = sessions._active.pop(session_id)
            sessions._streams.pop(session_id)
        sessions.recover()
        process.wait(timeout=10)

        detail = sessions.detail(session_id)
        entry = detail["turns"][0]["approvals"][0]
        self.assertEqual((entry["decision"], entry["by"], detail["turns"][0]["outcome"]), ("cancelled", "crash", "interrupted"))
        self.assertEqual(self.answers(), [])

    def test_a_protocol_hearth_does_not_know_stops_the_turn_by_name(self) -> None:
        cases = (({"FAKE_ASK": json.dumps([{"subtype": "hook_callback"}])}, "unknown control request, hook_callback"),
                 ({"FAKE_ASK": json.dumps([{"no_id": True}])}, "without its ID"),
                 ({"FAKE_ASK": json.dumps([{"nowait": True}, {"tool": 7}])}, "without its ID"),
                 ({"FAKE_INIT": "error"}, "refused initialize"), ({"FAKE_INIT": "silent", "FAKE_SESSION": "hang"}, "did not answer initialize"))
        for number, (env, why) in enumerate(cases):
            wait = 0.3 if env.get("FAKE_INIT") == "silent" else sessions.INITIALIZE_SECONDS  # Short only where nothing answers: a slow start is not silence.
            with self.subTest(why=why, env=env), mock.patch.dict(os.environ, env), mock.patch.object(sessions, "INITIALIZE_SECONDS", wait):
                session_id = self.new()
                sessions.send(session_id, "Run it", f"send-000{number}")
                turn = self.settled(session_id)["turns"][0]
                self.assertEqual(turn["outcome"], "failed")
                self.assertTrue(turn["error"].startswith("claude_protocol_changed: "), turn["error"])
                self.assertIn(why, turn["error"])
                self.assertEqual(bool(turn["approvals"]), "nowait" in env.get("FAKE_ASK", ""))
                if turn["approvals"]:  # One was waiting when the unknown request came: refused first, never allowed.
                    self.assertEqual((turn["approvals"][0]["decision"], turn["approvals"][0]["reason"]), ("refused", "claude_protocol_changed"))

    def test_a_long_message_arrives_whole_and_a_late_failure_from_another_turn_changes_nothing(self) -> None:
        message = "word " * 3990  # More than a pipe holds at once, so it is written in parts while the agent starts.
        session_id = self.ask()
        self.approvals(session_id, pending=1)
        task_dir = self.home / ".hearth/tasks" / session_id
        sessions._protocol_changed(task_dir, "00-an-earlier-turn", sessions._active[session_id], "late")
        self.assertNotIn("protocol_error", runner._read(task_dir)["runs"][0])
        sessions.answer(session_id, "req-1", False)
        self.settled(session_id)
        os.environ.pop("FAKE_ASK")
        sessions.send(session_id, message, "send-0002")
        self.settled(session_id)

        self.assertEqual(self.calls()[-1]["prompt"], message.strip())

    def test_a_turn_is_refused_when_settings_exclude_commands_from_the_sandbox_or_the_guard_is_too_long(self) -> None:
        (self.home / ".claude").mkdir(exist_ok=True)
        (self.home / ".claude/settings.json").write_text(json.dumps({"sandbox": {"excludedCommands": ["docker *"]}}), encoding="utf-8")
        excluded = self.new()
        sessions.send(excluded, "Hello", "send-0001")
        (self.home / ".claude/settings.json").unlink()
        with mock.patch.object(sessions, "GUARD_LIMIT", 3):
            long = self.new()
            sessions.send(long, "Hello", "send-0002")

        self.assertTrue(sessions.detail(excluded)["turns"][0]["error"].startswith("sandbox_excluded_commands: "))
        self.assertTrue(sessions.detail(long)["turns"][0]["error"].startswith("git_guard_too_large: "))
        self.assertEqual(self.calls(), [])

    def test_hearth_runs_the_projects_check_after_a_claude_turn_that_changed_files(self) -> None:
        self.write_projects(check="echo host-check", providers=("claude",))
        os.environ["FAKE_SESSION"] = "edit"
        session_id = self.new()
        sessions.send(session_id, "Change it", "send-0001")
        for _ in range(200):
            check = sessions.detail(session_id)["turns"][0]["check"]
            if check and check["finished"]:
                break
            time.sleep(0.05)

        self.assertEqual((check["command"], check["outcome"], check["tail"]), ("echo host-check", "done", "host-check"))


class GeminiSessionTests(SessionTestCase):
    """ADR-0052: Gemini conversations through agy, against a fake agy that answers as agy 1.5.28 did in the 2026-12-10 probe."""

    def test_the_menu_lists_gemini_and_orchestrator_models_with_their_efforts(self) -> None:
        self.assertEqual(sessions.options()["agents"]["antigravity"]["models"],
                         [{"id": "gemini-4-neon", "name": "Gemini 4 Neon", "efforts": ["low", "medium", "high"], "default_effort": None, "current": True},
                          {"id": "gemini-4-carbon", "name": "Gemini 4 Carbon", "efforts": ["medium"], "default_effort": None, "current": True},
                          {"id": "gemini-pro-orchestrator", "name": "Orchestrator (Carbon)", "efforts": [], "default_effort": None, "current": True}])
        self.assertEqual(sessions._choice("demo", "antigravity", "gemini-4-neon-high", "low"), ("gemini-4-neon", "low"))
        with self.assertRaises(sessions.SessionError):
            sessions._choice("demo", "antigravity", "gemini-4-carbon", "high")  # Not one of the efforts agy lists for it.
        self.assertEqual(sessions._default_model("antigravity"), "gemini-4-neon")  # agy's own default may name an effort.
        (self.home / ".hearth/models.json").write_text(json.dumps({"antigravity": "gemini-4-carbon-high"}), encoding="utf-8")
        self.assertEqual(sessions._default_model("antigravity"), "gemini-4-carbon")

    def test_orchestrator_turns_omit_effort_on_create_and_when_switching_models(self) -> None:
        model = "gemini-pro-orchestrator"
        for effort in (None, ""):
            session_id = sessions.create("demo", "antigravity", "read", model, effort, f"request-orchestrator-{effort}")["id"]
            sessions.send(session_id, "Say hello", "send-0001")
            self.settled(session_id)
        session_id = self.new("antigravity", "read", "gemini-4-neon")
        sessions.send(session_id, "Switch models", "send-0001", model=model)
        self.settled(session_id)
        with self.assertRaisesRegex(sessions.SessionError, "does not offer effort"):
            sessions.choose(session_id, model, "medium")
        for call in self.calls():
            self.assertEqual(call["argv"][call["argv"].index("--model") + 1], model)
            self.assertNotIn("--effort", call["argv"])

    def test_the_codex_and_agy_catalogs_are_read_at_the_same_time(self) -> None:
        # Found by the desktop resume test: read one after the other, a fresh backend's first listing took twice as long, and
        # the page could not answer the app's quit in time.
        real = subprocess.run
        def slow(*args, **kwargs):
            time.sleep(2)
            return real(*args, **kwargs)
        with mock.patch.object(sessions.subprocess, "run", side_effect=slow):
            began = time.monotonic()
            sessions.options()
        self.assertLess(time.monotonic() - began, 3.5)  # One after the other would take over 4.

    def test_agys_catalog_is_not_read_when_no_project_offers_gemini(self) -> None:
        self.write_projects(check="true", providers=("claude", "codex"))
        real = subprocess.run
        with mock.patch.object(sessions.subprocess, "run", side_effect=real) as run:
            self.assertEqual(sessions.options()["agents"]["antigravity"]["models"], [])
        self.assertFalse(any(call.args[0][1:] == ["models"] for call in run.call_args_list))

    def test_an_editing_turn_streams_denies_every_command_and_the_next_resumes_the_conversation(self) -> None:
        session_id = self.new("antigravity", "edit", model="gemini-4-neon")
        sessions.send(session_id, "Say hello", "send-0001")
        first = self.settled(session_id)
        sessions.send(session_id, "Again", "send-0002")
        turns = self.settled(session_id)["turns"]

        one, two = self.calls()
        self.assertEqual(json.loads(one["stdin"]), {"event": "user", "message": {"content": "Say hello"}})
        self.assertEqual(one["rest"], "")  # One line, then stdin closed.
        self.assertNotIn("Say hello", one["argv"])
        self.assertEqual(one["argv"][:4], ["--model", "gemini-4-neon", "--effort", "medium"])
        for flag in ("--input-format", "--output-format", "--print=", "accept-edits"):
            self.assertIn(flag, one["argv"])
        self.assertEqual(json.loads(one["argv"][one["argv"].index("--settings") + 1]), {"permissions": {"deny": ["command(*)"]}})
        self.assertEqual(two["argv"][:2], ["--conversation", "agy-conversation-1"])
        self.assertEqual(two["argv"][2:], one["argv"])
        self.assertTrue(first["resumable"])
        self.assertIn("Shell commands are unavailable", first["commands"]["description"])
        self.assertEqual(first["commands"]["host_check"], "true")
        self.assertEqual([(turn["outcome"], turn["session_id"], turn["model_used"]) for turn in turns], [("done", "agy-conversation-1", None)] * 2)
        items = transcript.read(session_id, turns[0]["dir"], 0)["items"]
        self.assertEqual([item for item in items if item["kind"] == "delta"],
                         [{"kind": "delta", "text": "Hel"}, {"kind": "delta", "text": "lo\n", "end": True}])

    def test_read_only_also_denies_writes_in_the_worktree_and_full_access_skips_permissions(self) -> None:
        read_id = self.new("antigravity", "read")
        sessions.send(read_id, "Look", "send-0001")
        self.settled(read_id)
        full_id = self.new("antigravity", "full")
        sessions.send(full_id, "Do it", "send-0002")
        self.settled(full_id)

        read, full = self.calls()
        self.assertEqual(read["argv"][read["argv"].index("--mode") + 1], "plan")
        self.assertEqual(json.loads(read["argv"][read["argv"].index("--settings") + 1]),
                         {"permissions": {"deny": ["command(*)", "write_file(*)"]}})
        self.assertIn("--dangerously-skip-permissions", full["argv"])
        self.assertNotIn("--settings", full["argv"])
        self.assertIn("Full access: your own Gemini setup", sessions.detail(full_id)["commands"]["description"])

    def test_with_no_catalog_and_no_model_gemini_gets_no_effort_either(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_AGY_CATALOG": ""}):
            session_id = self.new("antigravity", "edit", model=None)
        sessions.send(session_id, "Hi", "send-0001")
        self.settled(session_id)
        (call,) = self.calls()
        self.assertNotIn("--model", call["argv"])
        self.assertNotIn("--effort", call["argv"])

    def test_stop_keeps_the_partial_reply_and_a_stopped_turn_can_still_be_resumed(self) -> None:
        os.environ["FAKE_SESSION"] = "hang"
        session_id = self.new("antigravity", "edit")
        sessions.send(session_id, "Wait", "send-0001")
        self.started(session_id)
        pid = runner._read(self.home / ".hearth/tasks" / session_id)["runs"][-1]["pid"]

        sessions.stop(session_id, "01-session-antigravity")

        detail = sessions.detail(session_id)
        self.assertEqual((detail["turns"][0]["outcome"], detail["turns"][0]["stopped_by"]), ("cancelled", "keeper"))
        self.assertFalse(runner._alive(pid))
        self.assertTrue(detail["resumable"])  # The conversation's ID came on the events before the result.
        self.assertIn({"kind": "delta", "text": "Hel"}, transcript.read(session_id, detail["turns"][0]["dir"], 0)["items"])

    def test_a_refused_model_and_refused_commands_are_said(self) -> None:
        session_id = self.new("antigravity", "edit", model="no-such-model")
        with mock.patch.dict(os.environ, {"FAKE_SESSION": "refuse-model"}):
            sessions.send(session_id, "One", "send-0001")
            refused = self.settled(session_id)["turns"][0]
        with mock.patch.dict(os.environ, {"FAKE_SESSION": "denied"}):
            sessions.send(session_id, "Two", "send-0002", None, "gemini-4-neon", "low")
            denied = self.settled(session_id)["turns"][1]

        self.assertEqual((refused["outcome"], refused["model_refused"]), ("failed", True))
        self.assertIn("not recognized as a known model", refused["error"])
        self.assertEqual((denied["outcome"], denied["denied"], denied["warnings"]), ("done", ["Bash"], ["jetski: no output produced"]))
        items = transcript.read(session_id, denied["dir"], 0)["items"]
        self.assertIn({"kind": "output", "text": 'permission check failed for "ls"', "error": True}, items)

    def test_removed_project_refuses_send_cleanly_and_still_archives(self) -> None:
        session_id = self.new("antigravity", "edit")
        (self.home / ".hearth/projects.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(sessions.SessionError) as raised:
            sessions.send(session_id, "Hi", "send-orphan-1")
        self.assertEqual(raised.exception.status, 409)
        self.assertIn("Project settings", str(raised.exception))
        archived = sessions.archive(session_id)
        self.assertTrue(archived["archived"])
