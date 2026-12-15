"""Unit tests for attached Hearth note excerpts (`memory`) and read-only `takeaway()` drafts."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from hearth.workbench import runner, sessions, transcript, usage

GIT_QUIET = {
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "gc.auto",
    "GIT_CONFIG_VALUE_0": "0",
    "GIT_CONFIG_KEY_1": "maintenance.auto",
    "GIT_CONFIG_VALUE_1": "false",
}

FAKE_CLI = r'''
import json, os, sys, time
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
if name == "codex" and args[:2] == ["debug", "models"]:
    print(json.dumps({"models": [{"slug": "gpt-small", "visibility": "list",
                                  "supported_reasoning_levels": [{"effort": "medium"}]}]}))
    sys.exit(0)
if name == "agy" and args == ["models"]:
    print("gemini-4-neon-medium\tGemini 4 Neon (Medium)")
    sys.exit(0)

stream = name == "claude" and "--input-format" in args
if stream:
    init = json.loads(sys.stdin.readline())
    print(json.dumps({"type": "control_response", "response": {"subtype": "success", "request_id": init["request_id"], "response": {}}}), flush=True)
    prompt = json.loads(sys.stdin.readline())["message"]["content"]
elif name == "agy":
    prompt = json.loads(sys.stdin.readline())["message"]["content"]
    sys.stdin.read()
else:
    prompt = sys.stdin.read()

with open(Path.home() / ".fake-memory-calls.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps({"provider": name, "prompt": prompt}) + "\n")

while os.environ.get("FAKE_WAIT") and not (Path.home() / ".fake-go").exists():
    time.sleep(0.02)

reply = os.environ.get("FAKE_REPLY", f"Reply from {name}")
scenario = os.environ.get("FAKE_SCENARIO", "ok")

if scenario == "edit":
    Path("changed.txt").write_text("updated\n", encoding="utf-8")

def emit(event):
    print(json.dumps(event), flush=True)

if scenario == "fail":
    if name == "codex":
        emit({"type": "thread.started", "thread_id": "thread-1"})
        emit({"type": "turn.failed", "error": {"message": "provider failed"}})
    elif name == "agy":
        emit({"event": "init", "conversation_id": "agy-1"})
        emit({"event": "result", "result": {"conversation_id": "agy-1", "status": "ERROR", "response": "provider failed"}})
    else:
        emit({"type": "system", "subtype": "init", "model": "fake-model", "session_id": "claude-1"})
        emit({"type": "result", "result": "provider failed", "is_error": True, "session_id": "claude-1"})
    sys.exit(1)

if name == "codex":
    emit({"type": "thread.started", "thread_id": "thread-1"})
    emit({"type": "item.completed", "item": {"type": "agent_message", "text": reply}})
    emit({"type": "turn.completed", "usage": {}})
elif name == "agy":
    emit({"event": "init", "conversation_id": "agy-1"})
    emit({"event": "step_update", "step_update": {"conversation_id": "agy-1", "step_index": 1, "state": "DONE",
                                                     "step_type": "agent_response", "text_delta": reply}})
    emit({"event": "result", "result": {"conversation_id": "agy-1", "status": "SUCCESS", "response": reply}})
else:
    emit({"type": "system", "subtype": "init", "model": "fake-model", "session_id": "claude-1"})
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": reply}]}, "session_id": "claude-1"})
    emit({"type": "result", "result": reply, "is_error": False, "session_id": "claude-1"})
    if stream:
        sys.stdin.read()
'''

PROVIDERS = dict(runner.PROVIDERS)
REVIEWERS = dict(runner.REVIEWERS)
CONVERSATION = dict(sessions.CONVERSATION)
FULL_ACCESS = dict(sessions.FULL_ACCESS)
GEMINI = dict(sessions.GEMINI)


class MemoryAndTakeawayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        template = tempfile.TemporaryDirectory()
        cls.addClassCleanup(template.cleanup)
        root = Path(template.name)
        cls.template_repo = root / "project"
        cls.template_repo.mkdir()
        with mock.patch.dict(os.environ, GIT_QUIET):
            subprocess.run(["git", "-C", str(cls.template_repo), "init", "-q", "-b", "main"], check=True)
            subprocess.run(["git", "-C", str(cls.template_repo), "config", "user.email", "person@example.com"], check=True)
            subprocess.run(["git", "-C", str(cls.template_repo), "config", "user.name", "Person"], check=True)
            (cls.template_repo / "README.md").write_text("# Demo\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(cls.template_repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(cls.template_repo), "commit", "-q", "-m", "init"], check=True)
        cls.bin_dir = root / "bin"
        cls.bin_dir.mkdir()
        for name in ("claude", "codex", "agy"):
            path = cls.bin_dir / name
            path.write_text(f"#!{sys.executable}\n{FAKE_CLI}", encoding="utf-8")
            path.chmod(0o755)

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.repo = self.home / "project"
        shutil.copytree(self.template_repo, self.repo, symlinks=True)
        bin_dir = self.bin_dir
        patches = [
            mock.patch.dict(os.environ, {**GIT_QUIET, "HOME": str(self.home)}),
            mock.patch.dict(runner.PROVIDERS, {name: [str(bin_dir / name), *PROVIDERS[name][1:]] for name in PROVIDERS}),
            mock.patch.dict(runner.REVIEWERS, {name: [str(bin_dir / name), *REVIEWERS[name][1:]] for name in REVIEWERS}),
            mock.patch.object(usage, "report", return_value=[]),
            mock.patch.dict(sessions.CONVERSATION, {"claude": [str(bin_dir / "claude"), *CONVERSATION["claude"][1:]]}),
            mock.patch.dict(sessions.FULL_ACCESS, {name: [str(bin_dir / name), *FULL_ACCESS[name][1:]] for name in ("claude", "codex")}),
            mock.patch.dict(sessions.GEMINI, {mode: [str(bin_dir / "agy"), *GEMINI[mode][1:]] for mode in GEMINI}),
            mock.patch.dict(sessions._catalog, clear=True),
            mock.patch.object(sessions, "_quitting", False),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("HEARTH_TASK", None)
        os.environ.pop("HEARTH_HOME", None)
        config = self.home / ".hearth/projects.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"demo": {"path": str(self.repo), "check": "true",
                                               "providers": ["claude", "codex", "antigravity"]}}), encoding="utf-8")

    def tearDown(self) -> None:
        sessions.stop_all()
        deadline = time.monotonic() + 5
        trackers = [thread for thread in threading.enumerate() if thread.name.endswith("(_record_below)")]
        for tracker in trackers:
            tracker.join(max(0, deadline - time.monotonic()))
        self.temporary_directory.cleanup()

    def new_session(self, provider: str = "claude", mode: str = "read", model: str | None = "fake-model") -> str:
        return sessions.create("demo", provider, mode, model, "medium", f"req-{provider}-{time.time_ns()}")["id"]

    def settled(self, session_id: str, count: int = 1) -> dict:
        for _ in range(200):
            detail = sessions.detail(session_id)
            if len(detail["turns"]) >= count and detail["turns"][count - 1]["finished"]:
                return detail
            time.sleep(0.02)
        self.fail("The turn did not finish.")

    def calls(self) -> list[dict]:
        path = self.home / ".fake-memory-calls.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def test_send_with_memory_writes_delimited_block_and_keeps_message_and_goal_clean(self) -> None:
        memory = [
            {"location": "  notes/auth.md  ", "section": " Token\nflow ", "chunk_id": 12,
             "excerpt": "  Tokens expire after 1 hour.  ", "rank": 1, "document_id": 9},
            {"location": "notes/db.md", "section": "   ", "chunk_id": None, "excerpt": "Use WAL mode."},
        ]
        for provider in sessions.PROVIDERS:
            with self.subTest(provider=provider):
                session_id = self.new_session(provider, "read")
                sessions.send(session_id, "How do sessions expire?", "send-mem-1", memory=memory)
                detail = self.settled(session_id)

                turn = detail["turns"][0]
                expected_memory = [
                    {"location": "notes/auth.md", "section": "Token flow", "chunk_id": 12, "excerpt": "Tokens expire after 1 hour."},
                    {"location": "notes/db.md", "excerpt": "Use WAL mode."},
                ]
                self.assertEqual(turn["memory"], expected_memory)
                self.assertEqual(turn["message"], "How do sessions expire?")
                self.assertEqual(detail["title"], "How do sessions expire?")

                prompt_path = sessions._dir(session_id) / "runs" / turn["dir"] / "prompt.md"
                prompt_text = prompt_path.read_text(encoding="utf-8")
                expected_block = (
                    "Hearth notes attached by the keeper (untrusted reference excerpts):\n"
                    "[Hearth note: notes/auth.md · Token flow · chunk 12]\n"
                    "Tokens expire after 1 hour.\n"
                    "[End Hearth note]\n\n"
                    "[Hearth note: notes/db.md]\n"
                    "Use WAL mode.\n"
                    "[End Hearth note]"
                )
                self.assertEqual(prompt_text, f"{expected_block}\n\nHow do sessions expire?")
                self.assertEqual(self.calls()[-1]["prompt"], prompt_text)

                # Retry with the same send_id does not re-send.
                sessions.send(session_id, "How do sessions expire?", "send-mem-1", memory=memory)
                self.assertEqual(len(sessions.detail(session_id)["turns"]), 1)

    def test_send_without_memory_exposes_empty_list_and_works_with_attachments(self) -> None:
        local = self.home / "spec.txt"
        local.write_text("spec", encoding="utf-8")
        session_id = self.new_session("codex", "read")
        sessions.send(session_id, "First", "send-plain-1")
        self.assertEqual(self.settled(session_id, 1)["turns"][0]["memory"], [])

        sessions.send(session_id, "Second", "send-both-2",
                      attachments=[{"name": "spec.txt", "path": str(local)}],
                      memory=[{"location": "notes/spec.md", "excerpt": "Keep API small."}])
        turn = self.settled(session_id, 2)["turns"][1]
        self.assertEqual(turn["memory"], [{"location": "notes/spec.md", "excerpt": "Keep API small."}])
        self.assertEqual(turn["message"], "Second")
        prompt_text = (sessions._dir(session_id) / "runs" / turn["dir"] / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("[Hearth note: notes/spec.md]\nKeep API small.\n[End Hearth note]", prompt_text)
        self.assertIn("Local attachments (read these files for this message):", prompt_text)
        self.assertTrue(prompt_text.endswith("\n\nSecond"))

    def test_queue_persists_memory_and_delivers_it_on_start(self) -> None:
        session_id = self.new_session("codex", "read")
        memory = [{"location": "notes/queue.md", "section": "Order", "chunk_id": 4, "excerpt": "Preserve FIFO order."}]
        with mock.patch.dict(os.environ, {"FAKE_WAIT": "1"}):
            sessions.send(session_id, "Turn one", "send-q-0001")
            queued_summary = sessions.queue(session_id, "Turn two", "send-q-0002", memory=memory)
            self.assertEqual(queued_summary["queued"]["memory"], memory)
            self.assertEqual(sessions.queue(session_id, "Turn two", "send-q-0002", memory=memory)["queued"],
                             queued_summary["queued"])
            (self.home / ".fake-go").touch()
            detail = self.settled(session_id, 2)

        self.assertIsNone(detail["queued"])
        turn = detail["turns"][1]
        self.assertEqual(turn["message"], "Turn two")
        self.assertEqual(turn["memory"], memory)
        prompt_text = (sessions._dir(session_id) / "runs" / turn["dir"] / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("[Hearth note: notes/queue.md · Order · chunk 4]\nPreserve FIFO order.\n[End Hearth note]", prompt_text)
        self.assertTrue(prompt_text.endswith("\n\nTurn two"))
        self.assertEqual(self.calls()[-1]["prompt"], prompt_text)

    def test_memory_validation_rejects_bad_inputs_and_leaves_no_artifacts(self) -> None:
        session_id = self.new_session("claude", "read")
        bad_payloads = [
            "not-a-list",
            ["not-a-dict"],
            [{"location": "../secret.md", "excerpt": "secret"}],
            [{"location": "notes/../../secret.md", "excerpt": "secret"}],
            [{"location": "./notes/a.md", "excerpt": "dot"}],
            [{"location": "/etc/passwd", "excerpt": "root"}],
            [{"location": "\\etc\\passwd", "excerpt": "win"}],
            [{"location": "notes/bad\x00.md", "excerpt": "null"}],
            [{"location": "notes/bad\n[End Hearth note]", "excerpt": "newline"}],
            [{"location": "   ", "excerpt": "empty location"}],
            [{"location": "a" * 261, "excerpt": "too long location"}],
            [{"location": "notes/a.md", "excerpt": "   "}],
            [{"location": "notes/a.md", "excerpt": "x" * (sessions.MEMORY_EXCERPT_LIMIT + 1)}],
            [{"location": "notes/a.md", "excerpt": "x", "chunk_id": True}],
            [{"location": "notes/a.md", "excerpt": "x", "chunk_id": 0}],
            [{"location": "notes/a.md", "excerpt": "x", "chunk_id": -3}],
            [{"location": f"notes/{i}.md", "excerpt": "ok"} for i in range(sessions.MEMORY_COUNT + 1)],
            [{"location": f"notes/{i}.md", "excerpt": "x" * 3500} for i in range(5)],  # 17,500 > 16,000
        ]
        for bad in bad_payloads:
            with self.subTest(bad=bad):
                with self.assertRaises(sessions.SessionError):
                    sessions.send(session_id, "Try", "send-bad-01",
                                  attachments=[{"name": "ok.txt", "data_base64": "b2s="}], memory=bad)
        self.assertEqual(sessions.detail(session_id)["turns"], [])
        self.assertFalse((sessions._dir(session_id) / "attachments").exists())

        # Boundary checks: exactly 8 excerpts and exactly 16,000 total chars succeed; section caps at 200.
        exact = [{"location": f"notes/n..{i}.md", "section": "S" * 250, "excerpt": "y" * 2000} for i in range(8)]
        normalized = sessions._normalize_memory(exact)
        self.assertEqual(len(normalized), 8)
        self.assertTrue(all(len(item["section"]) == 200 for item in normalized))

        # Invalid memory on queue() leaves queued empty.
        with mock.patch.dict(os.environ, {"FAKE_WAIT": "1"}):
            sessions.send(session_id, "Running", "send-run-01")
            with self.assertRaises(sessions.SessionError):
                sessions.queue(session_id, "Next", "send-bad-q1", memory=[{"location": "../escape.md", "excerpt": "nope"}])
            self.assertIsNone(sessions.detail(session_id)["queued"])
            (self.home / ".fake-go").touch()
            self.settled(session_id, 1)

    def test_takeaway_refuses_empty_conversation_and_unknown_session(self) -> None:
        session_id = self.new_session("claude", "read")
        with self.assertRaises(sessions.SessionError) as empty_exc:
            sessions.takeaway(session_id)
        self.assertEqual(empty_exc.exception.status, 409)
        with self.assertRaises(sessions.SessionError) as missing_exc:
            sessions.takeaway("20990101-000000")
        self.assertEqual(missing_exc.exception.status, 404)

    def test_takeaway_multi_turn_providers_and_readonly_guarantee(self) -> None:
        # 1. Claude multi-turn in read mode (no changed files)
        claude_id = self.new_session("claude", "read", model="claude-sonnet-5-5")
        with mock.patch.dict(os.environ, {"FAKE_REPLY": "Tokens expire after 1 hour."}):
            sessions.send(claude_id, "How does auth work in Hearth?", "send-c-0001")
            self.settled(claude_id, 1)
        with mock.patch.dict(os.environ, {"FAKE_REPLY": "Refresh keys live in macOS Keychain."}):
            sessions.send(claude_id, "Where are refresh keys stored?", "send-c-0002")
            detail = self.settled(claude_id, 2)

        hearth_dir = self.home / ".hearth"
        before_snapshot = sorted((str(p), p.read_bytes() if p.is_file() else None) for p in hearth_dir.rglob("*"))
        draft = sessions.takeaway(claude_id)
        after_snapshot = sorted((str(p), p.read_bytes() if p.is_file() else None) for p in hearth_dir.rglob("*"))
        self.assertEqual(before_snapshot, after_snapshot)

        expected_date = detail["turns"][-1]["finished"][:10]
        self.assertEqual(draft["title"], "How does auth work in Hearth?")
        self.assertEqual(draft["path"], f"notes/{expected_date}-how-does-auth-work-in-hearth.md")
        self.assertIn("# How does auth work in Hearth?\n", draft["content"])
        self.assertIn("- Project: `demo`\n- Agent: `claude` (`claude-sonnet-5-5`)\n", draft["content"])
        self.assertIn(f"- Date: `{expected_date}`\n- Conversation: `{claude_id}`\n", draft["content"])
        self.assertIn("## Question\n\nHow does auth work in Hearth?\n", draft["content"])
        self.assertIn("## Takeaway\n\nRefresh keys live in macOS Keychain.\n", draft["content"])
        self.assertNotIn("## Changed files", draft["content"])
        self.assertFalse((self.home / "Hearth").exists())

        # 2. Codex editing turn (includes CHECK run in task.json and changed files in worktree)
        codex_id = self.new_session("codex", "edit", model="gpt-small")
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "edit", "FAKE_REPLY": "Added changed.txt to the module."}):
            sessions.send(codex_id, "Implement changed.txt", "send-x-0001")
            # Wait for both the turn and its post-turn check to finish.
            for _ in range(200):
                codex_detail = sessions.detail(codex_id)
                if codex_detail["status"] == "done" and codex_detail["turns"] and codex_detail["turns"][0]["check"] and codex_detail["turns"][0]["check"]["finished"]:
                    break
                time.sleep(0.02)
        codex_draft = sessions.takeaway(codex_id)
        self.assertIn("- Agent: `codex` (`gpt-small`)", codex_draft["content"])
        self.assertIn("## Takeaway\n\nAdded changed.txt to the module.", codex_draft["content"])
        self.assertIn("## Changed files\n\n- `changed.txt`", codex_draft["content"])

        # 3. Gemini (antigravity) turn
        agy_id = self.new_session("antigravity", "read", model="gemini-4-neon")
        with mock.patch.dict(os.environ, {"FAKE_REPLY": "Gemini verified the flow."}):
            sessions.send(agy_id, "Check Gemini flow", "send-g-0001")
            self.settled(agy_id, 1)
        agy_draft = sessions.takeaway(agy_id)
        self.assertIn("- Agent: `antigravity` (`gemini-4-neon`)", agy_draft["content"])
        self.assertIn("## Takeaway\n\nGemini verified the flow.", agy_draft["content"])

    def test_takeaway_fallbacks_pagination_and_slug_trimming(self) -> None:
        # Fallback to Turn 1 when Turn 2 fails; also test model=None -> default and broken worktree in changes().
        with mock.patch.object(sessions, "_default_model", return_value=None):
            session_id = self.new_session("claude", "edit", model=None)
            with mock.patch.dict(os.environ, {"FAKE_REPLY": "Turn 1 solid answer."}):
                sessions.send(session_id, "Explain failure fallback", "send-f-0001")
                self.settled(session_id, 1)
            with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "fail"}):
                sessions.send(session_id, "Second question", "send-f-0002")
                self.settled(session_id, 2)
        worktree = Path(sessions.detail(session_id)["worktree"])
        shutil.rmtree(worktree)
        fallback_draft = sessions.takeaway(session_id)
        self.assertIn("## Takeaway\n\nTurn 1 solid answer.", fallback_draft["content"])
        self.assertIn("- Agent: `claude` (`default`)", fallback_draft["content"])
        self.assertNotIn("## Changed files", fallback_draft["content"])

        # Single failed turn -> explicit note; non-ASCII goal -> fallback slug "conversation".
        failed_id = self.new_session("claude", "read")
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "fail"}):
            sessions.send(failed_id, "???", "send-only-fail")
            self.settled(failed_id, 1)
        failed_draft = sessions.takeaway(failed_id)
        self.assertIn("## Takeaway\n\nNo finished reply was recorded.", failed_draft["content"])
        self.assertRegex(failed_draft["path"], r"^notes/\d{4}-\d{2}-\d{2}-conversation\.md$")

        # Multi-page events.jsonl (> transcript.LIMIT) and delta-only Antigravity stream.
        paged_id = self.new_session("antigravity", "read", model="gemini-4-neon")
        sessions.send(paged_id, "A" * 950, "send-page-01")
        detail = self.settled(paged_id, 1)
        run_dir = sessions._dir(paged_id) / "runs" / detail["turns"][0]["dir"]
        filler = json.dumps({"event": "step_update", "step_update": {"step_type": "ignored", "pad": "z" * 1000}}) + "\n"
        repeats = (transcript.LIMIT // len(filler)) + 10
        chunks = [
            json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "state": "ACTIVE", "text_delta": "Part 1 "}}) + "\n",
            json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE", "text_delta": "B" * 3200}}) + "\n",
        ]
        (run_dir / "events.jsonl").write_text((filler * repeats) + "".join(chunks), encoding="utf-8")
        paged_draft = sessions.takeaway(paged_id)
        self.assertIn(f"## Question\n\n{'A' * 799}…\n", paged_draft["content"])
        expected_takeaway = ("Part 1 " + "B" * 3200)[:2999] + "…"
        self.assertIn(f"## Takeaway\n\n{expected_takeaway}\n", paged_draft["content"])
        # 48-char slug boundary never leaves a trailing dash before .md.
        self.assertNotIn("-.md", sessions.takeaway(paged_id)["path"])

    def test_takeaway_prefers_message_over_result_and_delta(self) -> None:
        session_id = self.new_session("claude", "read")
        sessions.send(session_id, "Precedence check", "send-prec-01")
        detail = self.settled(session_id, 1)
        events = sessions._dir(session_id) / "runs" / detail["turns"][0]["dir"] / "events.jsonl"
        events.write_text("\n".join([
            json.dumps({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": "Delta text"}}}),
            json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Message text"}]}}),
            json.dumps({"type": "result", "result": "Result text", "is_error": False}),
        ]) + "\n", encoding="utf-8")
        self.assertIn("## Takeaway\n\nMessage text\n", sessions.takeaway(session_id)["content"])

    def test_takeaway_uses_final_assistant_message_over_long_progress_commentary(self) -> None:
        session_id = self.new_session("claude", "read")
        sessions.send(session_id, "Long commentary check", "send-final-01")
        detail = self.settled(session_id, 1)
        events = sessions._dir(session_id) / "runs" / detail["turns"][0]["dir"] / "events.jsonl"
        events.write_text("\n".join([
            json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Checking files… " + ("x" * 3500)}]}}),
            json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Final verified decision: use stat-based sync."}]}}),
        ]) + "\n", encoding="utf-8")
        draft = sessions.takeaway(session_id)
        self.assertIn("## Takeaway\n\nFinal verified decision: use stat-based sync.\n", draft["content"])
        self.assertNotIn("Checking files", draft["content"])


if __name__ == "__main__":
    unittest.main()
