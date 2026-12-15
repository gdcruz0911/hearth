from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from hearth.service import HearthService
from hearth.store import SQLiteStore
from hearth.web import HearthWebApplication, HearthWebServer
from hearth.workbench import notes, projects, skills


HOST = "127.0.0.1:8765"


def signed_in(app: HearthWebApplication):
    """Redeem the app's launch link as the person's browser would, and return a respond() that sends the session."""
    launch = dict(app.respond("GET", app.launch_path, b"", {"Host": HOST}).headers)
    headers = {"Host": HOST, "Origin": f"http://{HOST}", "Cookie": launch["Set-Cookie"].split(";")[0],
               "X-Hearth-Session": launch["Location"].split("#session=")[1]}
    call = lambda method, path, body=b"": app.respond(method, path, body, headers)
    call.headers = headers
    return call


class HearthWebServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.database = self.root / "hearth.sqlite"
        self.note = self.root / "facts.md"
        self.note.write_text("# Operations\n\nThe deployment owner is Ada.\n", encoding="utf-8")
        self.selected_file = self.note
        self.service = HearthService(self.database)
        self.opened_urls: list[str] = []
        self.server = HearthWebServer(
            self.service,
            port=0,
            choose_file=lambda: self.selected_file,
            browser_opener=self.opened_urls.append,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self._sign_in()
        self._json_request("GET", "api/health")

    def tearDown(self) -> None:
        self.server.close()
        self.thread.join(timeout=2)
        self.service.close()
        self.temporary_directory.cleanup()

    def test_a_client_that_keeps_its_connection_open_does_not_starve_another(self) -> None:
        parsed = urlsplit(self.server.url)
        holder = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=3)
        holder.request("GET", self._path("api/health"), headers=self._session)
        held = holder.getresponse()
        held.read()
        self.addCleanup(holder.close)
        other = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=2)
        self.addCleanup(other.close)

        other.request("GET", self._path("api/documents"), headers=self._session)
        answered = other.getresponse()

        self.assertEqual((held.getheader("Connection"), answered.status), ("close", 200))

    def test_serves_a_capability_scoped_loopback_interface_without_cors(self) -> None:
        root_response, root_body = self._request("GET", self._path())
        self._session = {}
        relaunch_response, relaunch_body = self._request("GET", self._path())
        stylesheet_response, _ = self._request("GET", "/assets/dashboard.css")
        missing_token_response, _ = self._request("GET", "/api/health")
        bad_host_response, _ = self._request("GET", self._path(), host="example.test")

        self.assertEqual(root_response.status, 200)
        self.assertIn(b"Hearth", root_body)
        self.assertEqual(missing_token_response.status, 401)
        self.assertEqual(bad_host_response.status, 400)
        self.assertEqual(root_response.getheader("Cache-Control"), "no-store")
        self.assertIn("default-src 'self'", root_response.getheader("Content-Security-Policy"))
        self.assertNotRegex(root_response.getheader("Content-Security-Policy"), r"unsafe-inline|unsafe-eval")
        self.assertEqual(root_response.getheader("Referrer-Policy"), "no-referrer")
        self.assertIsNone(root_response.getheader("Access-Control-Allow-Origin"))

        self.assertEqual((relaunch_response.status, stylesheet_response.status), (401, 401))
        style = re.search(rb"<style>(.*?)</style>", relaunch_body, re.S)
        self.assertIsNotNone(style, "the relaunch page includes its stylesheet")
        digest = base64.b64encode(hashlib.sha256(style.group(1)).digest()).decode()
        policy = relaunch_response.getheader("Content-Security-Policy", "")
        self.assertIn(f"style-src 'self' 'sha256-{digest}'", [directive.strip() for directive in policy.split(";")])

    def test_import_inspection_and_search_keep_source_paths_out_of_normal_payloads(self) -> None:
        imported = self._json_request("POST", "api/import")
        documents = self._json_request("GET", "api/documents")
        inspection = self._json_request("GET", "api/documents/1")
        answer = self._json_request("POST", "api/search/report", {"question": "Who is the deployment owner?"})

        self.assertEqual(imported["import"]["document"]["name"], "facts.md")
        self.assertEqual(documents["documents"][0]["id"], 1)
        self.assertEqual(inspection["document"]["name"], "facts.md")
        self.assertEqual(inspection["pages"][0]["section"], "Operations")
        self.assertEqual(answer["status"], "supported")
        self.assertIn("Ada", answer["evidence"][0]["excerpt"])
        rendered = json.dumps({"import": imported, "documents": documents, "inspection": inspection})
        self.assertNotIn(str(self.note), rendered)
        self.assertNotIn("The deployment owner is Ada.", rendered)

    def test_previewed_reindex_requires_one_apply_and_refreshes_search(self) -> None:
        self._json_request("POST", "api/import")
        self.note.write_text("# Operations\n\nThe deployment owner is Lin.\n", encoding="utf-8")
        preview = self._json_request("POST", "api/documents/1/actions/reindex/preview")["preview"]

        applied = self._json_request("POST", f"api/previews/{preview['id']}/apply")["applied"]
        reused_response, reused = self._request("POST", self._path(f"api/previews/{preview['id']}/apply"))
        answer = self._json_request("POST", "api/search/report", {"question": "Who is the deployment owner?"})

        self.assertEqual(applied["action"], "reindex")
        self.assertEqual(reused_response.status, 409)
        self.assertIn(b"Preview the action again", reused)
        self.assertIn("Lin", answer["evidence"][0]["excerpt"])

    def test_previewed_record_removal_leaves_the_source_file_untouched(self) -> None:
        self._json_request("POST", "api/import")
        preview = self._json_request("POST", "api/documents/1/actions/remove/preview")["preview"]
        applied = self._json_request("POST", f"api/previews/{preview['id']}/apply")["applied"]
        documents = self._json_request("GET", "api/documents")

        self.assertEqual(applied["action"], "remove")
        self.assertTrue(self.note.is_file())
        self.assertEqual(documents["documents"], [])

    def test_open_browser_uses_the_launch_link(self) -> None:
        self.assertIsNone(self.server.open_browser())
        self.assertEqual(self.opened_urls, [self.server.url])

    def _sign_in(self) -> None:
        self._session: dict[str, str] = {}
        launched, _ = self._request("GET", urlsplit(self.server.url).path)
        self._session = {"Cookie": launched.getheader("Set-Cookie").split(";")[0],
                         "X-Hearth-Session": launched.getheader("Location").split("#session=")[1]}

    def _path(self, suffix: str = "") -> str:
        return f"/{suffix}"

    def _request(
        self, method: str, path: str, payload: dict[str, object] | None = None, host: str | None = None
    ) -> tuple[http.client.HTTPResponse, bytes]:
        parsed = urlsplit(self.server.url)
        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=3)
        encoded_payload = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {**self._session, "Origin": f"http://{parsed.hostname}:{parsed.port}"}
        headers |= {"Content-Type": "application/json"} if encoded_payload is not None else {}
        if host is None:
            connection.request(method, path, body=encoded_payload, headers=headers)
        else:
            connection.putrequest(method, path, skip_host=True)
            connection.putheader("Host", host)
            for name, value in headers.items():
                connection.putheader(name, value)
            if encoded_payload is not None:
                connection.putheader("Content-Length", str(len(encoded_payload)))
            connection.endheaders(encoded_payload)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response, body

    def _json_request(self, method: str, endpoint: str, payload: dict[str, object] | None = None) -> dict[str, object]:
        response, body = self._request(method, self._path(endpoint), payload)
        self.assertEqual(response.status, 200, body.decode("utf-8"))
        return json.loads(body)


class SessionEndpointTests(unittest.TestCase):
    """Sends and stops go straight to the sessions module, behind the same session, token, and Origin checks."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.service = HearthService(Path(self.temporary_directory.name) / "hearth.sqlite")
        self.addCleanup(self.temporary_directory.cleanup)
        self.addCleanup(self.service.close)

    def test_routes_reach_the_sessions_module_and_refusals_keep_their_status(self) -> None:
        class Refused(Exception):
            def __init__(self, message: str, status: int) -> None:
                super().__init__(message)
                self.status = status

        calls = []
        def send(*args, attachments=None, memory=None):
            calls.append(("send", *args, attachments, memory))
            raise Refused("A turn is still running.", 409)
        fake = types.SimpleNamespace(SessionError=Refused, listing=lambda: {"sessions": []}, detail=lambda id: {"id": id},
                                     create=lambda *args: calls.append(("create", *args)) or {"id": "s"}, send=send,
                                     stop=lambda *args: calls.append(("stop", *args)) or {"id": "s"},
                                     save_draft=lambda *args: calls.append(("draft", *args)) or {"text": "Hi", "at": 5},
                                     choose=lambda *args: calls.append(("choose", *args)) or {"id": "s"},
                                     changes=lambda *args: calls.append(("changes", *args)) or {"files": []},
                                     open_folder=lambda *args: calls.append(("open", *args)) or {"opened": "/w"},
                                     archive=lambda id, force=False: calls.append(("archive", id, force)) or {"id": id, "archived": True},
                                     takeaway=lambda id: calls.append(("takeaway", id)) or {"path": "notes/2026-12-15-s.md", "content": "# s\n", "title": "s"},
                                     queue=lambda *args, attachments=None, memory=None: calls.append(("queue", *args, attachments, memory)) or {"id": "s"},
                                     unqueue=lambda *args: calls.append(("unqueue", *args)) or {"id": "s"})
        app = HearthWebApplication(self.service, "token", workbench_sessions=fake)
        ask = signed_in(app)

        listed = ask("GET", "/api/sessions")
        created = ask("POST", "/api/sessions", b'{"project": "demo", "provider": "claude", "mode": "edit", "request": "r1234567"}')
        busy = ask("POST", "/api/sessions/s/send", b'{"message": "Hi", "send": "send-0001"}')
        stopped = ask("POST", "/api/sessions/s/stop", b'{"run": "01-session-claude"}')
        elsewhere = app.respond("POST", "/api/sessions/s/stop", b"{}", {**ask.headers, "Origin": "http://example.test"})
        drafted = ask("POST", "/api/sessions/s/draft", b'{"text": "Hi", "at": 5}')
        changed = ask("GET", "/api/sessions/s/changes")
        opened = ask("POST", "/api/sessions/s/open", b"{}")
        open_elsewhere = app.respond("POST", "/api/sessions/s/open", b"{}", {**ask.headers, "Origin": "http://example.test"})
        sent = ask("POST", "/api/sessions/s/send",
                   b'{"message": "Hi", "send": "send-0002", "draft_at": 5, "model": "opus", "effort": "max", "attachments": [{"name": "a.txt", "data_base64": "YQ=="}], "memory": [{"location": "notes/a.md", "excerpt": "Fact"}]}')
        chosen = ask("POST", "/api/sessions/s/settings", b'{"model": "opus", "effort": "high"}')
        choose_elsewhere = app.respond("POST", "/api/sessions/s/settings", b"{}", {**ask.headers, "Origin": "http://example.test"})
        queued = ask("POST", "/api/sessions/s/queue",
                     b'{"message": "Next", "send": "send-0003", "model": "opus", "effort": "low", "attachments": [{"name": "b.png", "data_base64": "Yg=="}], "memory": [{"location": "notes/b.md", "excerpt": "Ref"}]}')
        unqueued = ask("POST", "/api/sessions/s/unqueue", b"{}")
        queue_elsewhere = app.respond("POST", "/api/sessions/s/queue", b"{}", {**ask.headers, "Origin": "http://example.test"})
        archived = ask("POST", "/api/sessions/s/archive", b'{"force": true}')
        archive_elsewhere = app.respond("POST", "/api/sessions/s/archive", b"{}", {**ask.headers, "Origin": "http://example.test"})
        draft_takeaway = ask("POST", "/api/sessions/s/takeaway", b"{}")
        takeaway_elsewhere = app.respond("POST", "/api/sessions/s/takeaway", b"{}", {**ask.headers, "Origin": "http://example.test"})

        self.assertEqual([listed.status, created.status, busy.status, stopped.status, elsewhere.status], [200, 200, 409, 200, 403])
        self.assertEqual([drafted.status, changed.status, opened.status, open_elsewhere.status, sent.status], [200, 200, 200, 403, 409])
        self.assertEqual([chosen.status, choose_elsewhere.status, queued.status, unqueued.status, queue_elsewhere.status], [200, 403, 200, 200, 403])
        self.assertEqual([archived.status, archive_elsewhere.status, draft_takeaway.status, takeaway_elsewhere.status], [200, 403, 200, 403])
        self.assertEqual(json.loads(busy.body)["error"], "A turn is still running.")
        self.assertEqual(json.loads(draft_takeaway.body)["draft"]["path"], "notes/2026-12-15-s.md")
        self.assertEqual(calls, [("create", "demo", "claude", "edit", None, None, "r1234567"), ("send", "s", "Hi", "send-0001", None, None, None, None, None),
                                 ("stop", "s", "01-session-claude"), ("draft", "s", "Hi", 5), ("changes", "s"), ("open", "s"),
                                 ("send", "s", "Hi", "send-0002", 5, "opus", "max", [{"name": "a.txt", "data_base64": "YQ=="}], [{"location": "notes/a.md", "excerpt": "Fact"}]),
                                 ("choose", "s", "opus", "high"),
                                 ("queue", "s", "Next", "send-0003", "opus", "low", [{"name": "b.png", "data_base64": "Yg=="}], [{"location": "notes/b.md", "excerpt": "Ref"}]),
                                 ("unqueue", "s"), ("archive", "s", True), ("takeaway", "s")])

    def test_the_transcript_route_passes_conversation_run_and_offset_and_rejects_other_shapes(self) -> None:
        calls = []
        app = HearthWebApplication(self.service, "token", workbench_transcript=lambda *args: calls.append(args) or {"items": []})

        ask = signed_in(app)
        ok = ask("GET", "/api/workbench/transcript/20260930-120000/01-session-claude/42")
        bad = ask("GET", "/api/workbench/transcript/20260930-120000/01-session-claude/x")
        unknown = signed_in(HearthWebApplication(self.service, "token", workbench_transcript=lambda *args: None))(
            "GET", "/api/workbench/transcript/20260930-120000/01-session-claude/0")

        self.assertEqual((ok.status, calls), (200, [("20260930-120000", "01-session-claude", 42)]))
        self.assertEqual((bad.status, unknown.status), (400, 404))


class ProjectEndpointTests(unittest.TestCase):
    """The settings drawer's projects API: behind the session, token, and Origin checks, with refusals that say what to do."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.service = HearthService(self.root / "hearth.sqlite")
        self.addCleanup(self.service.close)
        patcher = mock.patch.dict(os.environ, {"HEARTH_HOME": str(self.root / "hearth")})
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.root / "notes").mkdir()

    def test_lists_saves_and_removes_a_non_git_folder_and_refuses_other_origins(self) -> None:
        app = HearthWebApplication(self.service, "token", workbench_projects=projects)
        ask = signed_in(app)
        project = json.dumps({"name": "notes", "path": str(self.root / "notes"), "providers": ["claude"], "check": ""}).encode()

        empty = ask("GET", "/api/projects")
        saved = ask("POST", "/api/projects", project)
        listed = ask("GET", "/api/projects")
        refused = ask("POST", "/api/projects", b'{"name": "Bad Name", "path": "/", "providers": ["claude"]}')
        elsewhere = app.respond("DELETE", "/api/projects/notes", b"", {**ask.headers, "Origin": "http://example.test"})
        post_elsewhere = app.respond("POST", "/api/projects", project, {**ask.headers, "Origin": "http://example.test"})
        removed = ask("DELETE", "/api/projects/notes")
        missing = ask("DELETE", "/api/projects/notes")

        self.assertEqual([empty.status, saved.status, listed.status, refused.status], [200, 200, 200, 400])
        self.assertEqual([elsewhere.status, post_elsewhere.status, removed.status, missing.status], [403, 403, 200, 400])
        self.assertEqual(json.loads(empty.body), {"projects": {}})
        self.assertEqual(json.loads(listed.body)["projects"]["notes"],
                         {"path": str((self.root / "notes").resolve()), "providers": ["claude"], "is_git": False})
        self.assertIn("Next:", json.loads(refused.body)["error"])
        self.assertEqual(json.loads(removed.body), {"projects": {}})
        self.assertTrue((self.root / "notes").is_dir(), "removing a project never deletes its folder")

    def test_the_page_removes_with_post_and_a_real_server_accepts_delete(self) -> None:
        server = HearthWebServer(self.service, port=0, browser_opener=lambda url: True, workbench_projects=projects)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.close)
        parsed = urlsplit(server.url)
        host = f"{parsed.hostname}:{parsed.port}"

        def request(method: str, path: str, body: bytes = b"", headers: dict | None = None) -> http.client.HTTPResponse:
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=3)
            self.addCleanup(connection.close)
            connection.request(method, path, body, {"Host": host, **(headers or {})})
            return connection.getresponse()

        launched = request("GET", parsed.path)
        session = {"Cookie": launched.getheader("Set-Cookie").split(";")[0], "Origin": f"http://{host}",
                   "X-Hearth-Session": launched.getheader("Location").split("#session=")[1], "Content-Type": "application/json"}
        for name in ("one", "two"):
            body = json.dumps({"name": name, "path": str(self.root / "notes"), "providers": ["codex"]}).encode()
            self.assertEqual(request("POST", "/api/projects", body, session).status, 200)

        self.assertEqual(request("POST", "/api/projects/one/delete", b"{}", session).status, 200)
        deleted = request("DELETE", "/api/projects/two", b"", session)

        self.assertEqual(deleted.status, 200)
        self.assertEqual(json.loads(deleted.read()), {"projects": {}})

    def test_without_the_workbench_the_projects_api_is_not_offered(self) -> None:
        ask = signed_in(HearthWebApplication(self.service, "token"))
        self.assertEqual(ask("GET", "/api/projects").status, 404)


class LoopbackBindTests(unittest.TestCase):
    def test_binding_never_looks_up_a_host_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory, mock.patch("socket.getfqdn", side_effect=AssertionError("looked up a name")):
            server = HearthWebServer(HearthService(Path(directory) / "web.sqlite"), port=0)
            server.close()


class DesktopModeTests(unittest.TestCase):
    """The desktop backend binds port 0, hands its secrets only to the shell's pipe, and proves it holds them."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        SQLiteStore(self.root / "web.sqlite").close()
        (self.root / ".hearth").mkdir()
        (self.root / ".hearth/profile.json").write_text(json.dumps({"format": "hearth-runtime-profile-v1", "database": str(self.root / "web.sqlite")}),
                                                        encoding="utf-8")

    def backend(self) -> tuple[subprocess.Popen, dict]:
        read, write = os.pipe()
        process = subprocess.Popen([sys.executable, "-m", "hearth.cli", "web", "--desktop",
                                    "--handshake-fd", str(write)], env=self.env(), pass_fds=(write,), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True)
        os.close(write)
        self.addCleanup(lambda: (process.kill(), process.wait(), process.stdout.close(), process.stderr.close()))
        with os.fdopen(read, encoding="utf-8") as pipe:
            handshake = json.loads(pipe.readline())
        return process, handshake

    def request(self, handshake: dict, path: str, credentials: bool = True) -> tuple[int, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", handshake["port"], timeout=5)
        headers = {"Cookie": f"{handshake['cookie_name']}={handshake['cookie']}", "X-Hearth-Session": handshake["token"]} if credentials else {}
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body

    @staticmethod
    def answer(token: str, challenge: str) -> str:
        return hmac.new(token.encode(), b"hearth-desktop-challenge\0" + challenge.encode(), hashlib.sha256).hexdigest()

    def test_the_backend_proves_it_holds_this_launchs_secret(self) -> None:
        _, handshake = self.backend()
        challenge = secrets.token_hex(32)

        status, body = self.request(handshake, f"/desktop/challenge?c={challenge}", credentials=False)

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["answer"], self.answer(handshake["token"], challenge))
        self.assertNotEqual(json.loads(body)["answer"], self.answer("another launch's token", challenge))
        for bad in ("short", "z" * 64, "a" * 300, ""):
            with self.subTest(challenge=bad):
                self.assertEqual(self.request(handshake, f"/desktop/challenge?c={bad}", credentials=False)[0], 400)

    def test_api_routes_need_the_handed_over_credentials_and_there_is_no_launch_link(self) -> None:
        _, handshake = self.backend()

        self.assertEqual(self.request(handshake, "/api/sessions")[0], 200)
        self.assertEqual(self.request(handshake, "/api/sessions", credentials=False)[0], 401)
        self.assertEqual(self.request(handshake, "/launch/anything", credentials=False)[0], 404)

    def test_the_secrets_never_reach_the_backends_output(self) -> None:
        process, handshake = self.backend()
        self.request(handshake, "/api/sessions")

        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=10), 0)
        output = process.stdout.read() + process.stderr.read()

        for secret in (handshake["cookie"], handshake["token"]):
            self.assertNotIn(secret, output)

    def test_a_restarted_backend_does_not_accept_the_old_secrets(self) -> None:
        first, old = self.backend()
        first.send_signal(signal.SIGTERM)
        first.wait(timeout=10)
        _, new = self.backend()
        stale = {**new, "cookie": old["cookie"], "token": old["token"]}
        challenge = secrets.token_hex(32)

        self.assertEqual(self.request(stale, "/api/sessions")[0], 401)
        answer = json.loads(self.request(new, f"/desktop/challenge?c={challenge}", credentials=False)[1])["answer"]
        self.assertNotEqual(answer, self.answer(old["token"], challenge))

    def test_only_the_desktop_backend_answers_a_challenge(self) -> None:
        service = HearthService(self.root / "browser.sqlite")
        self.addCleanup(service.close)
        app = HearthWebApplication(service, "token")
        call = signed_in(app)

        response = call("GET", f"/desktop/challenge?c={secrets.token_hex(32)}")

        self.assertNotEqual(response.status, 200)
        self.assertNotIn(b"answer", response.body)

    def test_the_desktop_backend_has_no_launch_link_even_for_its_own_token(self) -> None:
        service = HearthService(self.root / "desktop.sqlite")
        self.addCleanup(service.close)
        app = HearthWebApplication(service, "token")
        app.start_desktop_session(8765)

        self.assertEqual(app.respond("GET", "/launch/token", b"", {"Host": HOST}).status, 404)

    def test_two_desktop_backends_each_bind_a_free_port(self) -> None:
        _, first = self.backend()
        _, second = self.backend()

        self.assertNotEqual(first["port"], second["port"])
        self.assertEqual((self.request(first, "/api/sessions")[0], self.request(second, "/api/sessions")[0]), (200, 200))

    def env(self, **extra: str) -> dict[str, str]:
        return {"HOME": str(self.root), "PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(__file__).parents[1] / "src"), **extra}

    def test_desktop_flags_that_would_be_ignored_are_refused(self) -> None:
        for flags, named in ((["--desktop"], "--handshake-fd"), (["--handshake-fd", "3"], "--desktop"),
                             (["--desktop", "--handshake-fd", "3", "--port", "9000"], "--port")):
            with self.subTest(flags=flags):
                result = subprocess.run([sys.executable, "-m", "hearth.cli", "--database", str(self.root / "web.sqlite"), "web", *flags],
                                        env=self.env(), capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 2)
                self.assertIn(named, result.stderr)

    def test_the_handshake_goes_only_to_a_writable_pipe(self) -> None:
        command = [sys.executable, "-m", "hearth.cli", "web", "--desktop", "--handshake-fd"]
        stdout = subprocess.run([*command, "1"], env=self.env(), capture_output=True, text=True, timeout=30)
        saved = self.root / "handshake.txt"
        with saved.open("w") as file:
            to_file = subprocess.run([*command, str(file.fileno())], env=self.env(), pass_fds=(file.fileno(),), capture_output=True, text=True,
                                     timeout=30)
        read, write = os.pipe()
        read_end = subprocess.run([*command, str(read)], env=self.env(), pass_fds=(read,), capture_output=True, text=True, timeout=30)
        os.close(read)
        os.close(write)

        for name, result in (("stdout", stdout), ("a file", to_file), ("a pipe's read end", read_end)):
            with self.subTest(destination=name):
                self.assertEqual(result.returncode, 2)
                self.assertIn("writable pipe", result.stderr)
                self.assertNotIn("token", result.stdout)
        self.assertEqual(saved.read_text(encoding="utf-8"), "")

    def test_the_handshake_may_go_to_an_unnamed_socket_pair_but_not_a_named_socket(self) -> None:
        command = [sys.executable, "-m", "hearth.cli", "web", "--desktop", "--handshake-fd"]
        ours, theirs = socket.socketpair()
        process = subprocess.Popen([*command, str(theirs.fileno())], env=self.env(), pass_fds=(theirs.fileno(),),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        theirs.close()
        self.addCleanup(lambda: (process.kill(), process.wait(), ours.close()))
        with ours.makefile(encoding="utf-8") as pipe:
            self.assertIn("token", json.loads(pipe.readline()))
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(self.root / "s"))
        self.addCleanup(listener.close)

        named = subprocess.run([*command, str(listener.fileno())], env=self.env(), pass_fds=(listener.fileno(),), capture_output=True,
                               text=True, timeout=30)

        self.assertEqual(named.returncode, 2)
        self.assertIn("writable pipe", named.stderr)

    def test_a_backend_whose_app_died_during_startup_stops(self) -> None:
        read, write = os.pipe()
        launcher = subprocess.run([sys.executable, "-c", """
import subprocess, sys
backend = subprocess.Popen([sys.executable, "-m", "hearth.cli", "web", "--desktop", "--handshake-fd", sys.argv[2]],
                           pass_fds=(int(sys.argv[2]),), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(backend.pid)
""", str(self.root / "web.sqlite"), str(write)], env=self.env(), pass_fds=(write,), capture_output=True, text=True, timeout=30)
        os.close(write)
        backend = int(launcher.stdout)

        def kill_backend() -> None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(backend, signal.SIGKILL)

        self.addCleanup(kill_backend)
        with os.fdopen(read, encoding="utf-8") as pipe:
            pipe.readline()
        for _ in range(100):
            try:
                os.kill(backend, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        self.fail("a backend orphaned during startup kept running")

    def test_a_backend_whose_app_dies_after_it_started_up_but_before_the_handshake_stops(self) -> None:
        database = self.root / "web.sqlite"
        read, write = os.pipe()
        launcher = subprocess.Popen([sys.executable, "-c", """
import subprocess, sys, time
backend = subprocess.Popen([sys.executable, "-m", "hearth.cli", "web", "--desktop", "--handshake-fd", sys.argv[2]],
                           pass_fds=(int(sys.argv[2]),), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(backend.pid, flush=True)
time.sleep(60)
""", str(database), str(write)], env=self.env(), pass_fds=(write,), stdout=subprocess.PIPE, text=True)
        os.close(write)
        self.addCleanup(launcher.stdout.close)
        backend = int(launcher.stdout.readline())

        def kill_backend() -> None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(backend, signal.SIGCONT)
                os.kill(backend, signal.SIGKILL)

        self.addCleanup(kill_backend)
        while not database.exists():
            time.sleep(0.001)
        os.kill(backend, signal.SIGSTOP)
        launcher.kill()
        launcher.wait()
        os.kill(backend, signal.SIGCONT)
        with os.fdopen(read, encoding="utf-8") as pipe:
            pipe.readline()
        for _ in range(100):
            try:
                os.kill(backend, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        self.fail("the backend adopted its new parent as its owner and kept running")

    def test_the_desktop_backend_stops_when_the_app_that_started_it_dies(self) -> None:
        launcher = subprocess.Popen([sys.executable, "-c", """
import json, os, subprocess, sys, time
read, write = os.pipe()
backend = subprocess.Popen([sys.executable, "-m", "hearth.cli", "web", "--desktop", "--handshake-fd", str(write)],
                           pass_fds=(write,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
os.close(write)
print(backend.pid, json.loads(os.fdopen(read).readline())["port"], flush=True)
time.sleep(60)
""", str(self.root / "web.sqlite")], env=self.env(), stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(launcher.stdout.close)
        backend, port = map(int, launcher.stdout.readline().split())

        def kill_backend() -> None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(backend, signal.SIGKILL)

        self.addCleanup(kill_backend)

        launcher.kill()
        launcher.wait()
        for _ in range(100):
            try:
                os.kill(backend, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            self.fail("the orphaned backend kept running")
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()


class SessionTests(unittest.TestCase):
    """A launch link that works once, a cookie for the page, and cookie plus header token for every API route."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.service = HearthService(Path(self.temporary_directory.name) / "hearth.sqlite")
        self.addCleanup(self.temporary_directory.cleanup)
        self.addCleanup(self.service.close)
        self.app = HearthWebApplication(self.service, "launch-secret")

    def launch(self):
        return self.app.respond("GET", self.app.launch_path, b"", {"Host": HOST})

    def credentials(self) -> tuple[str, str]:
        launched = dict(self.launch().headers)
        return launched["Set-Cookie"].split(";")[0], launched["Location"].split("#session=")[1]

    def test_the_launch_link_works_once_and_sets_a_strict_http_only_cookie(self) -> None:
        first, second = self.launch(), self.launch()
        wrong = self.app.respond("GET", "/launch/guess", b"", {"Host": HOST})

        headers = dict(first.headers)
        self.assertEqual(first.status, 303)
        self.assertTrue(headers["Location"].startswith("/#session="))
        self.assertRegex(headers["Set-Cookie"], r"^hearth_8765=[^;]+; HttpOnly; SameSite=Strict; Path=/$")
        self.assertEqual((second.status, wrong.status), (410, 404))
        self.assertNotIn("Set-Cookie", dict(second.headers))
        self.assertEqual(self.app.respond("GET", "/launch-secret/", b"", {"Host": HOST}).status, 401)

    def test_only_one_of_simultaneous_redemptions_wins(self) -> None:
        results: list[int] = []
        barrier = threading.Barrier(8)

        def redeem() -> None:
            barrier.wait()
            results.append(self.launch().status)

        threads = [threading.Thread(target=redeem) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sorted(results), [303] + [410] * 7)

    def test_the_page_and_its_files_need_the_cookie(self) -> None:
        cookie, _ = self.credentials()
        for path in ("/", "/assets/dashboard.js", "/assets/notes.js", "/assets/skills.js"):
            with self.subTest(path=path):
                refused = self.app.respond("GET", path, b"", {"Host": HOST})
                allowed = self.app.respond("GET", path, b"", {"Host": HOST, "Cookie": cookie})
                self.assertEqual((refused.status, allowed.status), (401, 200))
        self.assertIn(b"hearth web", self.app.respond("GET", "/", b"", {"Host": HOST}).body)

    def test_api_routes_need_both_the_cookie_and_the_header_token(self) -> None:
        cookie, token = self.credentials()
        other = HearthWebApplication(self.service, "other-secret")
        other_cookie = dict(other.respond("GET", other.launch_path, b"", {"Host": HOST}).headers)["Set-Cookie"].split(";")[0]
        cases = {
            "neither": {},
            "cookie only": {"Cookie": cookie},
            "token only": {"X-Hearth-Session": token},
            "wrong token": {"Cookie": cookie, "X-Hearth-Session": token[:-1] + ("x" if token[-1] != "x" else "y")},
            "another server's cookie": {"Cookie": other_cookie, "X-Hearth-Session": token},
        }
        for name, headers in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.app.respond("GET", "/api/health", b"", {"Host": HOST, **headers}).status, 401)
        both = self.app.respond("GET", "/api/health", b"", {"Host": HOST, "Cookie": f"theme=dark; {cookie}", "X-Hearth-Session": token})
        self.assertEqual(both.status, 200)

    def test_a_post_needs_the_servers_own_origin(self) -> None:
        cookie, token = self.credentials()
        session = {"Host": HOST, "Cookie": cookie, "X-Hearth-Session": token}
        body = json.dumps({"question": "deployment owner"}).encode()
        for origin in (None, "null", "http://127.0.0.1:3000", "http://evil.test"):
            with self.subTest(origin=origin):
                headers = session | ({"Origin": origin} if origin is not None else {})
                self.assertEqual(self.app.respond("POST", "/api/search/report", body, headers).status, 403)
        self.assertEqual(self.app.respond("POST", "/api/search/report", body, session | {"Origin": f"http://{HOST}"}).status, 200)


class DashboardPageTests(unittest.TestCase):
    """The dashboard is the home page and holds the knowledge tools; nothing loads from another host."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.service = HearthService(Path(self.temporary_directory.name) / "hearth.sqlite")
        self.addCleanup(self.temporary_directory.cleanup)
        self.addCleanup(self.service.close)
        self.app = HearthWebApplication(self.service, "token")
        self.call = signed_in(self.app)

    def test_the_home_page_is_the_dashboard_and_retired_routes_are_gone(self) -> None:
        home = self.call("GET", "/")

        self.assertIn(b"Inbox", home.body)
        for path in ("/knowledge", "/assets/knowledge.js", "/assets/hub.js", "/api/workbench/tasks", "/api/map", "/api/sources", "/api/semantic-index"):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path).status, 404)

    def test_notes_skills_and_memory_controls_are_wired(self) -> None:
        home = self.call("GET", "/").body.decode()
        notes_script = self.call("GET", "/assets/notes.js")
        skills_script = self.call("GET", "/assets/skills.js")

        for element in ("notes-view", "notes-list", "notes-pad", "notes-path", "notes-save", "notes-rename", "notes-open", "notes-delete",
                        "skills-view", "skills-filter", "skills-search", "skills-list", "skills-detail", "skills-pad", "skills-status",
                        "convo-takeaway", "convo-memory", "convo-memory-menu", "convo-memory-query", "convo-memory-results", "convo-memory-chips"):
            self.assertIn(f'id="{element}"', home)
        self.assertIn('src="assets/notes.js"', home)
        self.assertIn('src="assets/skills.js"', home)
        self.assertEqual((notes_script.status, notes_script.content_type.split(";")[0]), (200, "application/javascript"))
        self.assertEqual((skills_script.status, skills_script.content_type.split(";")[0]), (200, "application/javascript"))

    def test_the_removed_answer_route_is_gone(self) -> None:
        self.assertEqual(self.call("POST", "/api/search", b'{"question": "x"}').status, 404)

    def test_the_shell_has_sessions_inbox_notes_and_skills_views_and_a_default_view_setting(self) -> None:
        home = self.call("GET", "/").body.decode()

        for view in ("sessions", "attention", "notes", "skills"):
            with self.subTest(view=view):
                self.assertIn(f'href="#/{view}" data-view="{view}"', home)
                self.assertRegex(home, f'class="view[^"]*" data-view="{view}"')
        self.assertIn('id="default-view"', home)
        for retired in ("hub", "tasks", "knowledge"):
            self.assertNotIn(f'data-view="{retired}"', home)
        self.assertIn('src="assets/shell.js"', home)

    def test_dashboard_assets_load_nothing_from_another_host_and_never_insert_html(self) -> None:
        for name, kind in (("assets/dashboard.css", "text/css"), ("assets/dashboard.js", "application/javascript"),
                           ("assets/notes.js", "application/javascript"), ("assets/skills.js", "application/javascript"),
                           ("assets/sessions.js", "application/javascript"), ("assets/shell.js", "application/javascript")):
            with self.subTest(asset=name):
                response = self.call("GET", f"/{name}")
                self.assertEqual((response.status, response.content_type.split(";")[0]), (200, kind))
                body = response.body.decode().replace('"http://www.w3.org/2000/svg"', "")
                self.assertNotRegex(body, r"https?://|@import|url\(")
                self.assertNotIn("innerHTML", body)
                self.assertNotIn("insertAdjacentHTML", body)


ASSETS = Path(__file__).parents[1] / "src/hearth/web_assets"
HOSTILE_URLS = ["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "data:text/html,<script>alert(1)</script>",
                "http://example.test/pr/1", "//example.test/pr/1", "/local", "not a url", "", None]


class HostileContentTests(unittest.TestCase):
    """Agent-written text can never run in the dashboard, which would let it act with the person's session."""

    def scripts(self) -> list[Path]:
        return sorted(ASSETS.glob("*.js"))

    def test_no_script_turns_text_into_markup_or_code(self) -> None:
        sinks = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|srcdoc|javascript:|setTimeout\(\s*[\"'`]"
        for script in self.scripts():
            with self.subTest(script=script.name):
                self.assertNotRegex(script.read_text(encoding="utf-8"), sinks)

    def test_every_link_is_an_internal_route_or_passes_the_https_check(self) -> None:
        for script in self.scripts():
            for target in re.findall(r"\.href\s*=\s*([^;]+);", script.read_text(encoding="utf-8")):
                with self.subTest(script=script.name, target=target):
                    self.assertRegex(target.strip(), r"^(`#/|safeLink\()")

    def test_the_pages_have_no_inline_scripts_or_event_handlers(self) -> None:
        for page in sorted(ASSETS.glob("*.html")):
            with self.subTest(page=page.name):
                html = page.read_text(encoding="utf-8")
                self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>")
                self.assertNotRegex(html, r"\son[a-z]+\s*=")

    @unittest.skipUnless(shutil.which("node"), "Node.js runs the link check when it is installed.")
    def test_safe_link_allows_only_https_urls(self) -> None:
        source = re.search(r"^function safeLink\(.*?^}", (ASSETS / "dashboard.js").read_text(encoding="utf-8"), re.M | re.S)
        self.assertIsNotNone(source, "dashboard.js defines safeLink")
        cases = HOSTILE_URLS + ["https://github.com/gdcruz0911/hearth/pull/68"]
        program = f"{source.group(0)}\nconsole.log(JSON.stringify({json.dumps(cases)}.map(safeLink)));"
        result = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True)

        self.assertEqual(json.loads(result.stdout), [None] * len(HOSTILE_URLS) + ["https://github.com/gdcruz0911/hearth/pull/68"])

    @unittest.skipUnless(shutil.which("node"), "Node.js runs the Markdown check when it is installed.")
    def test_agent_markdown_becomes_text_runs_and_markup_stays_text(self) -> None:
        source = re.search(r"^function markdown\(.*?^}", (ASSETS / "dashboard.js").read_text(encoding="utf-8"), re.M | re.S)
        self.assertIsNotNone(source, "dashboard.js defines markdown")
        text = "Run **all** of `a<b>`\nnext\n\n## Done\n- one\n2. two\n```\n<script>x</script>\n```\n<img src=x onerror=y>"
        program = f"{source.group(0)}\nconsole.log(JSON.stringify(markdown({json.dumps(text)})));"
        blocks = json.loads(subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout)

        self.assertEqual([block["kind"] for block in blocks], ["paragraph", "heading", "list", "list", "code", "paragraph"])
        self.assertEqual(blocks[0]["runs"], [{"text": "Run "}, {"strong": "all"}, {"text": " of "}, {"code": "a<b>"}, {"text": "\nnext"}])
        self.assertEqual((blocks[3]["ordered"], blocks[3]["start"]), (True, 2))
        self.assertEqual(blocks[4]["text"], "<script>x</script>")
        self.assertEqual(blocks[5]["runs"], [{"text": "<img src=x onerror=y>"}])


@unittest.skipUnless(shutil.which("node"), "Node.js checks the dashboard's scripts when it is installed.")
class DashboardScriptSyntaxTests(unittest.TestCase):
    def test_every_dashboard_script_parses(self) -> None:
        for script in sorted((Path(__file__).parents[1] / "src/hearth/web_assets").glob("*.js")):
            with self.subTest(script=script.name):
                checked = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
                self.assertEqual(checked.returncode, 0, checked.stderr)


class SearchReportEndpointTests(unittest.TestCase):
    """The Knowledge tab asks through search_report, which keeps accepted evidence apart from what was only retrieved."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        note = root / "operations.md"
        note.write_text("# Operations\n\nThe deployment owner is Ada.\n", encoding="utf-8")
        self.service = HearthService(root / "hearth.sqlite")
        self.service.import_document(str(note))
        self.addCleanup(self.temporary_directory.cleanup)
        self.addCleanup(self.service.close)
        self.app = HearthWebApplication(self.service, "token")
        self.call = signed_in(self.app)

    def ask(self, payload: dict) -> tuple[int, dict]:
        response = self.call("POST", "/api/search/report", json.dumps(payload).encode())
        return response.status, json.loads(response.body)

    def test_an_answer_carries_accepted_evidence_with_freshness_and_the_gates_limit(self) -> None:
        status, report = self.ask({"question": "Who is the deployment owner?"})

        self.assertEqual((status, report["status"], report["retrieval"]["mode"]), (200, "supported", "keyword"))
        self.assertIn("Ada", report["evidence"][0]["excerpt"])
        self.assertEqual(report["evidence"][0]["source"], "current")
        self.assertIn("does not show that the evidence answers", report["gate"]["note"])
        self.assertTrue(all("excerpt" not in candidate for candidate in report["candidates"]))

    def test_an_empty_question_is_refused(self) -> None:
        status, body = self.ask({"question": "  "})

        self.assertEqual(status, 400)
        self.assertIn("Enter a question", body["error"])


class NotesAndSkillsEndpointTests(unittest.TestCase):
    """Notes and Skills routes enforce session, Origin, path scope, and the 2 MiB editor body limit."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.notes_root = self.root / "Hearth"
        (self.notes_root / "notes").mkdir(parents=True)
        self.outside = self.root / "outside.md"
        self.outside.write_text("# Private\n\nSecret outside zebra token.\n", encoding="utf-8")
        self.skill_roots = {
            name: self.root / "skill-roots" / name
            for name in ("hearth", "claude", "codex", "agents", "gemini")
        }
        for folder in self.skill_roots.values():
            folder.mkdir(parents=True)
        (self.skill_roots["hearth"] / "demo").mkdir()
        (self.skill_roots["hearth"] / "demo" / "SKILL.md").write_text("---\nname: demo\ndescription: Demo skill\n---\nBody\n", encoding="utf-8")
        self.service = HearthService(self.root / "hearth.sqlite")
        self.service.import_document(str(self.outside))
        self.addCleanup(self.temporary_directory.cleanup)
        self.addCleanup(self.service.close)
        self.app = HearthWebApplication(
            self.service, "token",
            workbench_notes=notes, notes_root=self.notes_root,
            workbench_skills=skills, skills_roots=self.skill_roots,
        )
        self.call = signed_in(self.app)

    def test_notes_crud_and_scoped_search_never_leak_external_documents(self) -> None:
        saved = self.call("POST", "/api/notes/save", json.dumps({"path": "notes/alpha.md", "content": "# Alpha\n\nRemember zebra in Hearth.\n"}).encode())
        listed = self.call("GET", "/api/notes")
        read = self.call("GET", "/api/notes/read?path=notes/alpha.md")
        searched = self.call("POST", "/api/notes/search", json.dumps({"query": "zebra"}).encode())
        renamed = self.call("POST", "/api/notes/rename", json.dumps({"from": "notes/alpha.md", "to": "notes/beta.md"}).encode())
        bad_origin = self.app.respond("POST", "/api/notes/save", b'{"path":"notes/x.md","content":"x"}', {**self.call.headers, "Origin": "http://evil.test"})
        deleted = self.call("POST", "/api/notes/delete", json.dumps({"path": "notes/beta.md"}).encode())

        self.assertEqual([saved.status, listed.status, read.status, searched.status, renamed.status, bad_origin.status, deleted.status],
                         [200, 200, 200, 200, 200, 403, 200])
        hits = json.loads(searched.body)["hits"]
        self.assertEqual([hit["location"] for hit in hits], ["notes/alpha.md"])
        self.assertNotIn("outside.md", searched.body.decode())
        self.assertEqual(json.loads(read.body)["note"]["path"], "notes/alpha.md")
        self.assertEqual(json.loads(deleted.body)["deleted"], "notes/beta.md")

    def test_skills_list_read_both_forms_save_and_toggle_enforcing_origin(self) -> None:
        listed = self.call("GET", "/api/skills")
        read_path = self.call("GET", "/api/skills/hearth/demo")
        read_query = self.call("GET", "/api/skills/read?root=hearth&name=demo")
        toggled = self.call("POST", "/api/skills/toggle", json.dumps({"name": "demo", "target_root": "claude", "enabled": True}).encode())
        saved = self.call("POST", "/api/skills/save", json.dumps({"root": "hearth", "name": "demo", "content": "---\nname: demo\n---\nUpdated\n"}).encode())
        bad_origin = self.app.respond("POST", "/api/skills/toggle", b'{"name":"demo","target_root":"claude","enabled":false}', {**self.call.headers, "Origin": "http://evil.test"})

        self.assertEqual([listed.status, read_path.status, read_query.status, toggled.status, saved.status, bad_origin.status],
                         [200, 200, 200, 200, 200, 403])
        self.assertEqual(json.loads(read_path.body)["skill"]["content"], json.loads(read_query.body)["skill"]["content"])
        self.assertTrue((self.skill_roots["claude"] / "demo").is_symlink())
        self.assertIn("Updated", (self.skill_roots["hearth"] / "demo" / "SKILL.md").read_text(encoding="utf-8"))

    def test_editor_save_routes_accept_markdown_larger_than_64kb(self) -> None:
        server = HearthWebServer(self.service, port=0, workbench_notes=notes, notes_root=self.notes_root)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.close)
        parsed = urlsplit(server.url)
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=3)
        self.addCleanup(conn.close)
        conn.request("GET", parsed.path)
        launched = conn.getresponse()
        launched.read()
        headers = {
            "Cookie": launched.getheader("Set-Cookie").split(";")[0],
            "X-Hearth-Session": launched.getheader("Location").split("#session=")[1],
            "Origin": f"http://{parsed.hostname}:{parsed.port}",
            "Content-Type": "application/json",
        }
        big = "# Big note\n\n" + ("word " * 18_000) + "\n"  # ~90 KB > 64 KB default cap
        conn.request("POST", "/api/notes/save", body=json.dumps({"path": "notes/big.md", "content": big}).encode(), headers=headers)
        response = conn.getresponse()
        body = response.read()
        self.assertEqual(response.status, 200, body.decode("utf-8"))
        self.assertEqual((self.notes_root / "notes" / "big.md").read_text(encoding="utf-8"), big)


if __name__ == "__main__":
    unittest.main()
