from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import socketserver
import subprocess
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .domain import (
    CollectionHealth,
    DocumentInspection,
    ImportError,
    ImportSummary,
    ImportedDocument,
)
from .service import HearthService


_ASSET_DIRECTORY = Path(__file__).with_name("web_assets")
_MAX_REQUEST_BODY_BYTES = 64 * 1024
_MAX_EDITOR_BODY_BYTES = 2 * 1024 * 1024  # Covers large Markdown notes and SKILL.md saves.
_MAX_ATTACHMENT_BODY_BYTES = 36 * 1024 * 1024  # Covers 25 MiB base64 attachments + JSON envelope on send/queue only.
_PREVIEW_LIFETIME_SECONDS = 5 * 60
_CONNECTION_TIMEOUT_SECONDS = 5


class NativeChooserCancelled(ValueError):
    """Raised when a user dismisses a native local-file chooser."""


class WebRequestError(ValueError):
    """Raised for malformed browser input without exposing server internals."""


@dataclass(frozen=True)
class _PendingAction:
    action: str
    document_id: int
    arguments: Mapping[str, str]
    created_at: float


@dataclass(frozen=True)
class _WebResponse:
    status: HTTPStatus
    content_type: str
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()


# Its stylesheet is inline because every static file stays behind the cookie this page is shown without; the
# policy allows exactly this style by its hash. Colors are the dashboard's tokens (docs/design.md).
_RELAUNCH_STYLE = (b":root{--bg:#17191d;--text:#ebecef;--muted:#969da9;--ember:#f2a26e;color-scheme:dark}"
                   b"@media (prefers-color-scheme:light){:root{--bg:#f7f8fa;--text:#222b3c;--muted:#677184;--ember:#a8481c;color-scheme:light}}"
                   b"body{margin:0;padding:24px 32px;background:var(--bg);color:var(--muted);font:14px/1.5 system-ui,-apple-system,sans-serif}"
                   b"h1{display:flex;align-items:center;gap:8px;margin:0 0 14px;color:var(--text);font-size:19px;font-weight:600}"
                   b"h1::before{content:'';width:9px;height:9px;border-radius:50%;background:var(--ember)}")
_RELAUNCH_PAGE = (b"<!doctype html><meta charset=utf-8><title>Hearth</title><style>" + _RELAUNCH_STYLE + b"</style><h1>Hearth</h1>"
                  b"<p>This dashboard needs a fresh launch. Quit and reopen the Hearth app, or run <code>hearth web</code> in your terminal.</p>")
_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; "
    f"style-src 'self' 'sha256-{base64.b64encode(hashlib.sha256(_RELAUNCH_STYLE).digest()).decode()}'"
)


class HearthWebApplication:
    """Routes the local browser surface onto HearthService and workbench operations."""

    def __init__(
        self,
        service: HearthService,
        capability_token: str,
        choose_file: Callable[[], Path] = None,
        workbench_transcript: Callable[[str, str, int], Mapping[str, Any] | None] | None = None,
        workbench_sessions: Any = None,
        workbench_projects: Any = None,
        workbench_notes: Any = None,
        notes_root: Path | None = None,
        workbench_skills: Any = None,
        skills_roots: dict[str, Path] | None = None,
    ):
        self._service = service
        # Passed in by the CLI composition root so this module never imports the workbench.
        self._workbench_transcript = workbench_transcript
        self._workbench_sessions = workbench_sessions
        self._workbench_projects = workbench_projects
        self._workbench_notes = workbench_notes
        self._notes_root = notes_root
        self._workbench_skills = workbench_skills
        self._skills_roots = skills_roots
        self._launch_token = capability_token
        self._session_lock = threading.Lock()
        self._session: tuple[str, str, str] | None = None  # Cookie name, cookie value, header token.
        self._desktop = False  # Set by start_desktop_session: no launch link, and the challenge route answers.
        self._choose_file = choose_file or choose_local_file
        self._pending_actions: dict[str, _PendingAction] = {}

    @property
    def launch_path(self) -> str:
        return f"/launch/{self._launch_token}"

    def respond(self, method: str, raw_path: str, body: bytes, headers: Mapping[str, str] | None = None) -> _WebResponse:
        headers = headers or {}
        parsed = urlsplit(raw_path)
        path = parsed.path
        if self._desktop and path == "/desktop/challenge":
            return self._challenge(raw_path)
        if self._desktop and path.startswith("/launch/"):
            return self._not_found()
        if path.startswith("/launch/"):
            return self._launch(path.removeprefix("/launch/"), headers.get("Host", ""))
        relative_path = path.removeprefix("/")
        if not self._has_cookie(headers.get("Cookie", "")):
            if relative_path.startswith("api/"):
                return self._json_error(HTTPStatus.UNAUTHORIZED, "This dashboard session is not valid. Reopen the Hearth app, or run hearth web again.")
            return _WebResponse(HTTPStatus.UNAUTHORIZED, "text/html; charset=utf-8", _RELAUNCH_PAGE)
        if relative_path.startswith("api/") and not self._has_token(headers.get("X-Hearth-Session", "")):
            return self._json_error(HTTPStatus.UNAUTHORIZED, "This dashboard session is not valid. Reopen the Hearth app, or run hearth web again.")
        if method in ("POST", "DELETE") and headers.get("Origin") != f"http://{headers.get('Host', '')}":
            return self._json_error(HTTPStatus.FORBIDDEN, "Hearth accepts changes only from its own page.")
        try:
            if relative_path == "api/sessions" or relative_path.startswith("api/sessions/"):
                return self._conversation(method, relative_path, body)
            if relative_path == "api/projects" or relative_path.startswith("api/projects/"):
                return self._projects(method, relative_path, body)
            if relative_path == "api/notes" or relative_path.startswith("api/notes/"):
                return self._notes(method, relative_path, parsed.query, body)
            if relative_path == "api/skills" or relative_path.startswith("api/skills/"):
                return self._skills(method, relative_path, parsed.query, body)
            if method == "GET":
                return self._get(relative_path)
            if method == "POST":
                return self._post(relative_path, body)
            return self._json_error(HTTPStatus.METHOD_NOT_ALLOWED, "This local endpoint does not allow that method.")
        except NativeChooserCancelled:
            return self._json_error(HTTPStatus.CONFLICT, "No local file or folder was selected.")
        except (ImportError, WebRequestError) as exc:
            return self._json_error(HTTPStatus.BAD_REQUEST, str(exc))
        except (OSError, ValueError):
            return self._json_error(HTTPStatus.BAD_REQUEST, "The requested local action could not be completed.")
        except Exception:
            return self._json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Hearth could not complete that local action.")

    def start_desktop_session(self, port: int) -> dict[str, str]:
        """Instead of a launch link, the app receives the session over its private pipe and sets the cookie itself."""
        with self._session_lock:
            self._desktop = True
            self._session = (f"hearth_{port}", secrets.token_urlsafe(32), secrets.token_urlsafe(32))
        name, cookie, token = self._session
        return {"cookie_name": name, "cookie": cookie, "token": token}

    def _challenge(self, raw_path: str) -> _WebResponse:
        """Prove to the app, before it sends any credential, that this server holds this launch's secret."""
        challenge = parse_qs(urlsplit(raw_path).query).get("c", [""])[0]
        if not re.fullmatch(r"[0-9a-f]{32,128}", challenge):
            return self._json_error(HTTPStatus.BAD_REQUEST, "The challenge must be 32 to 128 lowercase hex characters.")
        answer = hmac.new(self._session[2].encode(), b"hearth-desktop-challenge\0" + challenge.encode(), hashlib.sha256).hexdigest()
        return self._json_response({"answer": answer})

    def _launch(self, token: str, host: str) -> _WebResponse:
        """Redeem the one-time launch link: exactly one request wins, even when several arrive together."""
        if not hmac.compare_digest(token, self._launch_token):
            return self._not_found()
        with self._session_lock:
            if self._session is not None:
                return _WebResponse(HTTPStatus.GONE, "text/html; charset=utf-8", _RELAUNCH_PAGE)
            name = f"hearth_{host.rsplit(':', 1)[-1] if ':' in host else 'web'}"
            self._session = (name, secrets.token_urlsafe(32), secrets.token_urlsafe(32))
        cookie = f"{name}={self._session[1]}; HttpOnly; SameSite=Strict; Path=/"
        return _WebResponse(HTTPStatus.SEE_OTHER, "text/plain; charset=utf-8", b"",
                            (("Set-Cookie", cookie), ("Location", f"/#session={self._session[2]}")))

    def _has_cookie(self, header: str) -> bool:
        if self._session is None:
            return False
        name, value, _ = self._session
        sent = [part.strip().split("=", 1) for part in header.split(";") if "=" in part]
        return any(key == name and hmac.compare_digest(found, value) for key, found in sent)

    def _has_token(self, token: str) -> bool:
        return self._session is not None and hmac.compare_digest(token, self._session[2])

    def _get(self, relative_path: str) -> _WebResponse:
        if relative_path == "":
            return self._asset("dashboard.html", "text/html; charset=utf-8")
        if relative_path == "assets/dashboard.css":
            return self._asset("dashboard.css", "text/css; charset=utf-8")
        if relative_path == "assets/dashboard.js":
            return self._asset("dashboard.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/sessions.js":
            return self._asset("sessions.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/shell.js":
            return self._asset("shell.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/notes.js":
            return self._asset("notes.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/skills.js":
            return self._asset("skills.js", "application/javascript; charset=utf-8")
        if relative_path == "api/health":
            return self._json_response(_health_payload(self._service.collection_health()))
        if relative_path == "api/documents":
            return self._json_response({"documents": [_document_payload(item) for item in self._service.list_documents()]})
        if relative_path.startswith("api/workbench/transcript/"):
            if self._workbench_transcript is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
            parts = relative_path.removeprefix("api/workbench/transcript/").split("/")
            if len(parts) != 3 or not parts[2].isdigit():
                return self._json_error(HTTPStatus.BAD_REQUEST, "Ask for a transcript as conversation/run/offset.")
            found = self._workbench_transcript(parts[0], parts[1], int(parts[2]))
            if found is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "No such conversation.")
            return self._json_response(found)
        if relative_path.startswith("api/documents/"):
            document_id = _document_id(relative_path.removeprefix("api/documents/"))
            inspection = self._service.inspect_document(document_id)
            if inspection is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "No imported document has that ID.")
            return self._json_response(_inspection_payload(inspection))
        return self._not_found()

    def _post(self, relative_path: str, body: bytes) -> _WebResponse:
        if relative_path == "api/import":
            summary = self._service.import_with_summary(str(self._choose_file()))
            return self._json_response({"import": _summary_payload(summary)})
        if relative_path == "api/search/report":
            payload = _json_body(body)
            question = payload.get("question")
            if not isinstance(question, str) or not question.strip():
                raise WebRequestError("Enter a question before searching the local collection.")
            return self._json_response(self._service.search_report(question))
        if relative_path.startswith("api/documents/") and relative_path.endswith("/preview"):
            prefix = relative_path.removesuffix("/preview")
            parts = prefix.split("/")
            if len(parts) != 5 or parts[:2] != ["api", "documents"] or parts[3] != "actions":
                return self._not_found()
            return self._preview(_document_id(parts[2]), parts[4])
        if relative_path.startswith("api/previews/") and relative_path.endswith("/apply"):
            preview_id = relative_path.removeprefix("api/previews/").removesuffix("/apply")
            if not preview_id or "/" in preview_id:
                return self._not_found()
            return self._apply(preview_id)
        return self._not_found()

    def _conversation(self, method: str, relative_path: str, body: bytes) -> _WebResponse:
        sessions = self._workbench_sessions
        if sessions is None:
            return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
        parts = relative_path.split("/")[2:]
        payload = _json_body(body) if method == "POST" else {}
        text = lambda key: payload.get(key) if isinstance(payload.get(key), str) else None  # noqa: E731
        try:
            if method == "GET" and not parts:
                return self._json_response(sessions.listing())
            if method == "GET" and len(parts) == 1:
                return self._json_response({"session": sessions.detail(parts[0])})
            if method == "POST" and not parts:
                return self._json_response({"session": sessions.create(text("project"), text("provider"), text("mode"), text("model"),
                                                                       text("effort"), text("request"))})
            if method == "POST" and len(parts) == 2 and parts[1] == "send":
                at = payload.get("draft_at")
                return self._json_response({"session": sessions.send(parts[0], text("message"), text("send"), at if isinstance(at, int) else None,
                                                                     text("model"), text("effort"), attachments=payload.get("attachments"),
                                                                     memory=payload.get("memory"))})
            if method == "POST" and len(parts) == 2 and parts[1] == "queue":
                return self._json_response({"session": sessions.queue(parts[0], text("message"), text("send"), text("model"), text("effort"),
                                                                      attachments=payload.get("attachments"), memory=payload.get("memory"))})
            if method == "POST" and len(parts) == 2 and parts[1] == "takeaway":
                return self._json_response({"draft": sessions.takeaway(parts[0])})
            if method == "POST" and len(parts) == 2 and parts[1] == "archive":
                return self._json_response({"session": sessions.archive(parts[0], force=payload.get("force") is True)})
            if method == "POST" and len(parts) == 2 and parts[1] == "unqueue":
                return self._json_response({"session": sessions.unqueue(parts[0])})
            if method == "POST" and len(parts) == 2 and parts[1] == "settings":
                return self._json_response({"session": sessions.choose(parts[0], text("model"), text("effort"))})
            if method == "POST" and len(parts) == 2 and parts[1] == "draft":
                return self._json_response({"draft": sessions.save_draft(parts[0], text("text"), payload.get("at"))})
            if method == "GET" and len(parts) == 2 and parts[1] == "changes":
                return self._json_response({"changes": sessions.changes(parts[0])})
            if method == "POST" and len(parts) == 2 and parts[1] == "open":
                return self._json_response(sessions.open_folder(parts[0]))
            if method == "POST" and len(parts) == 2 and parts[1] == "publish":
                return self._json_response({"session": sessions.publish(parts[0])})
            if method == "POST" and len(parts) == 2 and parts[1] == "answer":
                return self._json_response({"session": sessions.answer(parts[0], text("request") or "", payload.get("allow") is True)})
            if method == "POST" and len(parts) == 2 and parts[1] == "stop":
                return self._json_response({"session": sessions.stop(parts[0], text("run"))})
        except sessions.SessionError as exc:
            return self._json_error(HTTPStatus(exc.status), str(exc))
        return self._not_found()

    def _projects(self, method: str, relative_path: str, body: bytes) -> _WebResponse:
        """The settings drawer's projects: list, save one, or remove one from projects.json (its folder stays)."""
        projects = self._workbench_projects
        if projects is None:
            return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
        parts = relative_path.split("/")[2:]
        try:
            if method == "GET" and not parts:
                return self._json_response({"projects": projects.list_projects()})
            if method == "POST" and not parts:
                payload = _json_body(body)
                return self._json_response({"projects": projects.save_project(payload.get("name"), payload.get("path"),
                                                                              payload.get("providers"), payload.get("check"))})
            # The page's api() sends only GET and POST, so removing has a POST form beside DELETE.
            if (method == "DELETE" and len(parts) == 1) or (method == "POST" and len(parts) == 2 and parts[1] == "delete"):
                return self._json_response({"projects": projects.delete_project(parts[0])})
        except projects.ProjectError as exc:
            return self._json_error(HTTPStatus.BAD_REQUEST, str(exc))
        return self._not_found()

    def _notes(self, method: str, relative_path: str, query_string: str, body: bytes) -> _WebResponse:
        notes = self._workbench_notes
        if notes is None:
            return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
        parts = relative_path.split("/")[2:]
        payload = _json_body(body) if method == "POST" else {}
        query = parse_qs(query_string)
        try:
            if method == "GET" and not parts:
                return self._json_response(notes.list_notes(self._service, self._notes_root))
            if method == "GET" and parts == ["read"]:
                return self._json_response(notes.read_note(self._notes_root, query.get("path", [""])[0]))
            if method == "POST" and parts == ["save"]:
                return self._json_response(notes.save_note(self._service, self._notes_root, payload.get("path"), payload.get("content"),
                                                           expected_sha256=payload.get("expected_sha256")))
            if method == "POST" and parts == ["rename"]:
                return self._json_response(notes.rename_note(self._service, self._notes_root, payload.get("from"), payload.get("to")))
            if method == "POST" and parts == ["delete"]:
                return self._json_response(notes.delete_note(self._service, self._notes_root, payload.get("path")))
            if method == "POST" and parts == ["open"]:
                return self._json_response(notes.open_note(self._notes_root, payload.get("path")))
            if method == "POST" and parts == ["search"]:
                limit = payload.get("limit", 8)
                if isinstance(limit, bool) or not isinstance(limit, int):
                    raise WebRequestError("Search limit must be a whole number.")
                return self._json_response(notes.search_notes(self._service, self._notes_root, payload.get("query"), limit))
        except notes.NotesError as exc:
            return self._json_error(HTTPStatus(exc.status), str(exc))
        return self._not_found()

    def _skills(self, method: str, relative_path: str, query_string: str, body: bytes) -> _WebResponse:
        skills = self._workbench_skills
        if skills is None:
            return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
        parts = relative_path.split("/")[2:]
        payload = _json_body(body) if method == "POST" else {}
        query = parse_qs(query_string)
        try:
            if method == "GET" and not parts:
                return self._json_response(skills.list_skills(roots=self._skills_roots))
            if method == "GET" and parts == ["read"]:
                return self._json_response(skills.read_skill(query.get("root", [""])[0], query.get("name", [""])[0], roots=self._skills_roots))
            if method == "GET" and len(parts) == 2:
                return self._json_response(skills.read_skill(unquote(parts[0]), unquote(parts[1]), roots=self._skills_roots))
            if method == "POST" and parts == ["save"]:
                return self._json_response(skills.save_skill(payload.get("root"), payload.get("name"), payload.get("content"),
                                                             roots=self._skills_roots, expected_sha256=payload.get("expected_sha256")))
            if method == "POST" and parts == ["toggle"]:
                return self._json_response(skills.toggle_skill(payload.get("name"), payload.get("target_root"), payload.get("enabled"), roots=self._skills_roots))
            if method == "POST" and parts == ["promote"]:
                return self._json_response(skills.promote_skill(payload.get("from_root"), payload.get("name"), roots=self._skills_roots))
            if method == "POST" and parts == ["delete"]:
                return self._json_response(skills.delete_skill(payload.get("root"), payload.get("name"), payload.get("unlink_dependents", False), roots=self._skills_roots))
            if method == "POST" and parts == ["open"]:
                return self._json_response(skills.open_skill(payload.get("root"), payload.get("name"), roots=self._skills_roots))
        except skills.SkillsError as exc:
            return self._json_error(HTTPStatus(exc.status), str(exc))
        return self._not_found()

    def _preview(self, document_id: int, action: str) -> _WebResponse:
        self._discard_expired_previews()
        if action == "reindex":
            document = self._service.plan_reindex_document(document_id)
            preview = self._create_preview(action, document_id, {})
            return self._json_response(
                {
                    "preview": {
                        **preview,
                        "document": _document_payload(document),
                        "message": "Hearth will replace this document's derived pages and chunks from its current local source.",
                    }
                }
            )
        if action == "remove":
            document = self._service.plan_remove_document(document_id)
            preview = self._create_preview(action, document_id, {})
            return self._json_response(
                {
                    "preview": {
                        **preview,
                        "document": _document_payload(document),
                        "message": "Hearth will remove this local collection record and its derived index data. The source file will stay untouched.",
                    }
                }
            )
        return self._not_found()

    def _apply(self, preview_id: str) -> _WebResponse:
        self._discard_expired_previews()
        pending = self._pending_actions.pop(preview_id, None)
        if pending is None:
            return self._json_error(
                HTTPStatus.CONFLICT,
                "This preview is no longer available. Preview the action again before applying it.",
            )
        if pending.action == "reindex":
            summary = self._service.reindex_document_by_id(pending.document_id)
            return self._json_response({"applied": {"action": "reindex", "import": _summary_payload(summary)}})
        if pending.action == "remove":
            self._service.remove_document_by_id(pending.document_id)
            return self._json_response(
                {
                    "applied": {
                        "action": "remove",
                        "message": "The local collection record was removed. The source file was not changed.",
                    }
                }
            )
        return self._not_found()

    def _create_preview(self, action: str, document_id: int, arguments: Mapping[str, str]) -> dict[str, str]:
        preview_id = secrets.token_urlsafe(18)
        self._pending_actions[preview_id] = _PendingAction(action, document_id, arguments, time.monotonic())
        return {"id": preview_id, "action": action}

    def _discard_expired_previews(self) -> None:
        cutoff = time.monotonic() - _PREVIEW_LIFETIME_SECONDS
        for preview_id, pending in tuple(self._pending_actions.items()):
            if pending.created_at < cutoff:
                del self._pending_actions[preview_id]

    def _asset(self, name: str, content_type: str) -> _WebResponse:
        try:
            content = (_ASSET_DIRECTORY / name).read_bytes()
        except OSError:
            return self._json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Hearth web assets are unavailable.")
        return _WebResponse(HTTPStatus.OK, content_type, content)

    @staticmethod
    def _json_response(payload: Mapping[str, Any]) -> _WebResponse:
        return _WebResponse(
            HTTPStatus.OK,
            "application/json; charset=utf-8",
            json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        )

    @staticmethod
    def _json_error(status: HTTPStatus, message: str) -> _WebResponse:
        return _WebResponse(
            status,
            "application/json; charset=utf-8",
            json.dumps({"error": message}, separators=(",", ":")).encode("utf-8"),
        )

    def _not_found(self) -> _WebResponse:
        return self._json_error(HTTPStatus.NOT_FOUND, "This local Hearth page is unavailable.")


class HearthWebServer:
    """Single-process loopback server for Hearth's local browser interface."""

    def __init__(
        self,
        service: HearthService,
        *,
        port: int,
        browser_opener: Callable[[str], bool] = webbrowser.open,
        **application: Any,
    ):
        self._application = HearthWebApplication(service, secrets.token_urlsafe(32), **application)
        self._browser_opener = browser_opener
        self._http_server = _LoopbackHTTPServer(("127.0.0.1", port), _handler_type(self._application))
        self._http_server.timeout = 0.5
        self._serving = threading.Event()

    def start_desktop_session(self) -> dict[str, Any]:
        """The handshake the desktop app reads from its pipe: the port actually bound, and the session's secrets."""
        port = self._http_server.server_port
        return {"port": port, **self._application.start_desktop_session(port)}

    def request_stop(self) -> None:
        """Make serve_forever return between requests; safe from a signal handler, unlike shutdown() on its own thread."""
        threading.Thread(target=self._http_server.shutdown, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._http_server.server_port}{self._application.launch_path}"

    def open_browser(self) -> bool:
        return self._browser_opener(self.url)

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        self._serving.set()
        try:
            self._http_server.serve_forever(poll_interval=poll_interval)
        finally:
            self._serving.clear()

    def close(self) -> None:
        if self._serving.is_set():
            self._http_server.shutdown()
        self._http_server.server_close()


def choose_local_file() -> Path:
    return _choose_with_osascript(
        'POSIX path of (choose file with prompt "Choose a local document to import into Hearth")'
    )


def _choose_with_osascript(script: str) -> Path:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise ImportError("The local file chooser is available only on macOS.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ImportError("The local file chooser timed out before a selection was made.") from exc
    if result.returncode != 0:
        if "User canceled" in result.stderr or "User cancelled" in result.stderr:
            raise NativeChooserCancelled()
        raise ImportError("The local file chooser could not complete.")
    selected_path = result.stdout.strip()
    if not selected_path:
        raise NativeChooserCancelled()
    return Path(selected_path)


def _handler_type(application: HearthWebApplication) -> type[BaseHTTPRequestHandler]:
    class HearthWebRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802 - stdlib handler protocol
            self._respond("GET")

        def do_POST(self) -> None:  # noqa: N802 - stdlib handler protocol
            self._respond("POST")

        def do_DELETE(self) -> None:  # noqa: N802 - stdlib handler protocol
            self._respond("DELETE")

        def do_HEAD(self) -> None:  # noqa: N802 - stdlib handler protocol
            self._respond("HEAD")

        def do_OPTIONS(self) -> None:  # noqa: N802 - stdlib handler protocol
            self._respond("OPTIONS")

        def log_message(self, format: str, *args: object) -> None:
            """Keep capability URLs and local paths out of terminal logs."""

        def handle(self) -> None:
            try:
                super().handle()
            except TimeoutError:
                return

        def _respond(self, method: str) -> None:
            if not self._has_expected_host():
                response = HearthWebApplication._json_error(
                    HTTPStatus.BAD_REQUEST, "Hearth accepts only its loopback host."
                )
            else:
                application_method = "GET" if method == "HEAD" else method
                response = application.respond(
                    application_method, self.path, self._request_body() if method == "POST" else b"", self.headers
                )
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            for name, value in response.headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(response.body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            # One request per connection: this server handles one connection at a time, so a page that polls on a
            # kept-alive connection would otherwise starve every other request.
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(response.body)

        def _has_expected_host(self) -> bool:
            expected_host = f"127.0.0.1:{self.server.server_port}"
            return hmac.compare_digest(self.headers.get("Host", ""), expected_host)

        def _request_body(self) -> bytes:
            raw_length = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_length)
            except ValueError:
                raise WebRequestError("The local request length is invalid.") from None
            route = urlsplit(self.path).path.rstrip("/")
            if re.fullmatch(r"/api/sessions/[^/]+/(?:send|queue)", route):
                limit = _MAX_ATTACHMENT_BODY_BYTES
            elif route in ("/api/notes/save", "/api/skills/save"):
                limit = _MAX_EDITOR_BODY_BYTES
            else:
                limit = _MAX_REQUEST_BODY_BYTES
            if length < 0 or length > limit:
                raise WebRequestError("The local request is too large.")
            return self.rfile.read(length)

    return HearthWebRequestHandler


class _LoopbackHTTPServer(HTTPServer):
    """Avoid letting an incomplete loopback connection block the local UI indefinitely."""

    def server_bind(self) -> None:
        # HTTPServer names itself with socket.getfqdn, a reverse DNS lookup that stalled a CI Mac's startup for over
        # ten seconds (2026-10-09); a loopback server needs no name, so bind without it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def get_request(self) -> tuple[Any, Any]:
        request, client_address = super().get_request()
        request.settimeout(_CONNECTION_TIMEOUT_SECONDS)
        return request, client_address


def _json_body(body: bytes) -> Mapping[str, Any]:
    if not body:
        return {}
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebRequestError("The local request must contain valid JSON.") from exc
    if not isinstance(value, dict):
        raise WebRequestError("The local request must contain an object.")
    return value


def _document_id(raw_value: str) -> int:
    try:
        document_id = int(raw_value)
    except ValueError as exc:
        raise WebRequestError("The document ID is invalid.") from exc
    if document_id < 1:
        raise WebRequestError("The document ID is invalid.")
    return document_id


def _document_payload(document: ImportedDocument) -> dict[str, Any]:
    return {
        "id": document.id,
        "name": document.name,
        "page_count": document.page_count,
        "chunk_count": document.chunk_count,
    }


def _summary_payload(summary: ImportSummary) -> dict[str, Any]:
    return {"document": _document_payload(summary.document)}


def _health_payload(health: CollectionHealth) -> dict[str, Any]:
    return {
        "document_count": health.document_count,
        "page_count": health.page_count,
        "chunk_count": health.chunk_count,
        "unavailable_source_count": health.unavailable_source_count,
        "changed_source_count": health.changed_source_count,
        "baseline_reindex_count": health.baseline_reindex_count,
        "stale_chunking_count": health.stale_chunking_count,
        "source_attention": [
            {"document_id": item.document_id, "document_name": item.document_name, "status": item.status}
            for item in health.source_attention
        ],
    }


def _inspection_payload(inspection: DocumentInspection) -> dict[str, Any]:
    return {
        "document": _document_payload(inspection.document),
        "pages": [
            {
                "page_number": page.page_number,
                "section": page.section,
                "extraction_method": page.extraction_method,
                "ocr_confidence": page.ocr_confidence,
                "chunks": [
                    {"id": chunk.id, "char_start": chunk.char_start, "char_end": chunk.char_end}
                    for chunk in page.chunks
                ],
            }
            for page in inspection.pages
        ],
    }
