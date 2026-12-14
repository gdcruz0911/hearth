from __future__ import annotations

import base64
import fcntl
import hashlib
import hmac
import json
import re
import resource
import secrets
import socketserver
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .embedding import IndexBuildCancelled, IndexBusy, IndexBuildStopped
from .domain import (
    CollectionHealth,
    Chunk,
    DocumentRelationship,
    DocumentInspection,
    ImportError,
    ImportSummary,
    ImportedDocument,
    SourceImportPlan,
    SourceImportResult,
    SourceCandidate,
    SourceRoot,
)
from .service import HearthService


_ASSET_DIRECTORY = Path(__file__).with_name("web_assets")
_MAX_REQUEST_BODY_BYTES = 64 * 1024
_MAX_ATTACHMENT_BODY_BYTES = 36 * 1024 * 1024  # Covers 25 MiB base64 attachments + JSON envelope on send/queue only.
_PREVIEW_LIFETIME_SECONDS = 5 * 60
_TASK_PREVIEW_LIFETIME_SECONDS = 2 * 60  # ADR-0037; the knowledge previews above keep their own.
_TASK_ACTIONS = frozenset({"cancel", "answer", "approve-tests"})  # ADR-0037's first actions; publishing stays terminal-only.
_CONNECTION_TIMEOUT_SECONDS = 5
_MAP_RELATIONSHIP_LIMIT = 120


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
class _PendingTaskAction:
    session: str
    task_id: str
    action: str
    arguments: Mapping[str, str]
    fingerprint: str
    created_at: float


@dataclass(frozen=True)
class _PendingSourceImport:
    plan: SourceImportPlan
    created_at: float


@dataclass
class _SemanticIndexJob:
    total: int
    completed: int
    status: str
    cancellation_requested: threading.Event
    started_at: float
    cpu_started_at: float
    phase: str = "preparing local model"
    semantic_index_status: str | None = None
    error: str | None = None
    warning: str | None = None


@dataclass(frozen=True)
class _WebResponse:
    status: HTTPStatus
    content_type: str
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()


# Its stylesheet is inline because ADR-0037 keeps every static file behind the cookie this page is shown without; the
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
    """Routes the local browser surface onto existing HearthService operations."""

    def __init__(
        self,
        service: HearthService,
        capability_token: str,
        choose_file: Callable[[], Path] = None,
        source_roots: tuple[Path, ...] = (),
        workbench_tasks: Callable[[], Mapping[str, Any]] | None = None,
        workbench_transcript: Callable[[str, str, int], Mapping[str, Any] | None] | None = None,
        workbench_diff: Callable[[str], Mapping[str, Any] | None] | None = None,
        workbench_task_state: Callable[[str, str], str | None] | None = None,
        workbench_task_action: Callable[[str, str, Mapping[str, str], str], Mapping[str, Any] | None] | None = None,
        workbench_sessions: Any = None,
        workbench_projects: Any = None,
        rebuild_state: Path | None = None,
    ):
        self._service = service
        # ADR-0041: direct sessions (listing, detail, create, send, stop, SessionError); sends and stops need no preview.
        # ADR-0044 adds saving a draft and opening the work folder, also without one; the changes view only reads.
        self._workbench_sessions = workbench_sessions
        self._workbench_projects = workbench_projects
        self._rebuild_state = rebuild_state  # ~/.hearth/rebuild.json, so a crash mid-rebuild is reported (ADR-0038); None in tests.
        self._semantic_index_thread: threading.Thread | None = None
        self._rebuild_claim = None  # rebuild.lock, held exclusively while this backend's rebuild owns the record.
        self._stopping = False  # Set once shutdown begins, so no rebuild starts after the wait for one.
        self._workbench_transcript = workbench_transcript
        self._workbench_diff = workbench_diff
        # ADR-0037: the launch token works once; a cookie and a header token, both held only in memory, replace it.
        self._launch_token = capability_token
        self._session_lock = threading.Lock()
        self._session: tuple[str, str, str] | None = None  # Cookie name, cookie value, header token.
        self._desktop = False  # Set by start_desktop_session: no launch link, and the challenge route answers.
        # Passed in by the CLI, the composition root, so this module never imports the workbench (CODE-1).
        self._workbench_tasks = workbench_tasks
        self._choose_file = choose_file or choose_local_file
        self._source_roots = source_roots
        self._pending_actions: dict[str, _PendingAction] = {}
        self._pending_source_imports: dict[str, _PendingSourceImport] = {}
        # The task's state fingerprint for an action (None when the task or action is unavailable), and the action itself,
        # which rechecks that fingerprint where it applies and returns None if the task changed since.
        self._workbench_task_state = workbench_task_state
        self._workbench_task_action = workbench_task_action
        self._pending_task_actions: dict[str, _PendingTaskAction] = {}
        self._pending_task_actions_lock = threading.Lock()
        self._semantic_index_job: _SemanticIndexJob | None = None
        self._semantic_index_job_lock = threading.Lock()

    @property
    def launch_path(self) -> str:
        return f"/launch/{self._launch_token}"

    def respond(self, method: str, raw_path: str, body: bytes, headers: Mapping[str, str] | None = None) -> _WebResponse:
        headers = headers or {}
        path = urlsplit(raw_path).path
        if self._desktop and path == "/desktop/challenge":
            return self._challenge(raw_path)
        if self._desktop and path.startswith("/launch/"):
            return self._not_found()  # The desktop app has no launch link (ADR-0038).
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
            # A missing or null Origin is refused too, so another site cannot make the person's browser post here.
            return self._json_error(HTTPStatus.FORBIDDEN, "Hearth accepts changes only from its own page.")
        try:
            if relative_path == "api/sessions" or relative_path.startswith("api/sessions/"):
                return self._conversation(method, relative_path, body)
            if relative_path == "api/projects" or relative_path.startswith("api/projects/"):
                return self._projects(method, relative_path, body)
            if method == "GET":
                return self._get(relative_path)
            if method == "POST" and relative_path.startswith("api/tasks/"):
                return self._task_action(relative_path, body, headers.get("X-Hearth-Session", ""))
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
        """ADR-0038: instead of a launch link, the app receives the session over its private pipe and sets the cookie itself."""
        with self._session_lock:
            self._desktop = True
            self._session = (f"hearth_{port}", secrets.token_urlsafe(32), secrets.token_urlsafe(32))
        name, cookie, token = self._session
        return {"cookie_name": name, "cookie": cookie, "token": token}

    def _challenge(self, raw_path: str) -> _WebResponse:
        """Prove to the app, before it sends any credential, that this server holds this launch's secret (ADR-0038)."""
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
            # Cookies are not isolated by port, so the name carries it; two servers never overwrite each other's.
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
        if relative_path == "assets/hub.js":
            return self._asset("hub.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/sessions.js":
            return self._asset("sessions.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/shell.js":
            return self._asset("shell.js", "application/javascript; charset=utf-8")
        if relative_path == "assets/knowledge.js":
            return self._asset("knowledge.js", "application/javascript; charset=utf-8")
        if relative_path == "api/health":
            return self._json_response(_health_payload(self._service.collection_health()))
        if relative_path == "api/documents":
            return self._json_response({"documents": [_document_payload(item) for item in self._service.list_documents()]})
        if relative_path == "api/map":
            return self._json_response(_collection_map_payload(self._service))
        if relative_path == "api/sources":
            return self._json_response({"roots": [_source_root_payload(item) for item in self._service.source_roots(self._source_roots)]})
        if relative_path == "api/semantic-index":
            return self._json_response({"job": self._semantic_index_job_payload()})
        if relative_path == "api/workbench/tasks":
            if self._workbench_tasks is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
            return self._json_response(self._workbench_tasks())
        if relative_path.startswith("api/workbench/transcript/"):
            if self._workbench_transcript is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
            parts = relative_path.removeprefix("api/workbench/transcript/").split("/")
            if len(parts) != 3 or not parts[2].isdigit():
                return self._json_error(HTTPStatus.BAD_REQUEST, "Ask for a transcript as task/run/offset.")
            found = self._workbench_transcript(parts[0], parts[1], int(parts[2]))
            if found is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "No such task.")
            return self._json_response(found)
        if relative_path.startswith("api/workbench/diff/"):
            if self._workbench_diff is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "The workbench is not connected to this interface.")
            task_id = relative_path.removeprefix("api/workbench/diff/")
            if not task_id or "/" in task_id:
                return self._json_error(HTTPStatus.BAD_REQUEST, "Ask for a diff as diff/task.")
            found = self._workbench_diff(task_id)
            if found is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "No such task.")
            return self._json_response(found)
        if relative_path.startswith("api/relationships/"):
            left_document_id, right_document_id = _relationship_document_ids(
                relative_path.removeprefix("api/relationships/")
            )
            relationship = next(
                (
                    item
                    for item in self._service.document_relationships(limit=_MAP_RELATIONSHIP_LIMIT)
                    if (item.left_chunk.document_id, item.right_chunk.document_id)
                    == (left_document_id, right_document_id)
                ),
                None,
            )
            if relationship is None:
                return self._json_error(HTTPStatus.NOT_FOUND, "No current semantic relationship has those sources.")
            return self._json_response({"relationship": _relationship_payload(relationship)})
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
        if relative_path == "api/sources/preview":
            return self._source_import_preview()
        if relative_path == "api/semantic-index/preview":
            return self._semantic_index_preview()
        if relative_path == "api/semantic-index/cancel":
            return self._json_response({"job": self._cancel_semantic_index_rebuild()})
        if relative_path.startswith("api/source-previews/") and relative_path.endswith("/apply"):
            preview_id = relative_path.removeprefix("api/source-previews/").removesuffix("/apply")
            if not preview_id or "/" in preview_id:
                return self._not_found()
            return self._apply_source_import(preview_id)
        if relative_path == "api/search/report":
            payload = _json_body(body)
            question = payload.get("question")
            if not isinstance(question, str) or not question.strip():
                raise WebRequestError("Enter a question before searching the local collection.")
            # Accepted evidence with freshness, kept apart from what was only retrieved (design.md UI-7).
            return self._json_response(self._service.search_report(question, keyword_only=payload.get("keyword") is True))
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
                                                                     text("model"), text("effort"), attachments=payload.get("attachments"))})
            if method == "POST" and len(parts) == 2 and parts[1] == "queue":
                return self._json_response({"session": sessions.queue(parts[0], text("message"), text("send"), text("model"), text("effort"),
                                                                      attachments=payload.get("attachments"))})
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

    def _task_action(self, relative_path: str, body: bytes, session: str) -> _WebResponse:
        parts = relative_path.split("/")
        if (len(parts) != 6 or parts[3] != "actions" or parts[4] not in _TASK_ACTIONS or parts[5] not in ("preview", "apply")
                or self._workbench_task_state is None or self._workbench_task_action is None):
            return self._not_found()
        task_id, action, payload = parts[2], parts[4], _json_body(body)
        if parts[5] == "preview":
            arguments = payload.get("arguments", {})
            if not isinstance(arguments, dict) or not all(isinstance(value, str) for value in arguments.values()):
                raise WebRequestError("Action input must be text.")
            if action == "answer" and not str(arguments.get("text", "")).strip():
                raise WebRequestError("Write an answer before previewing it.")
            fingerprint = self._workbench_task_state(task_id, action)
            if fingerprint is None:
                return self._json_error(HTTPStatus.CONFLICT, "This action is not available for this task.")
            preview_id = secrets.token_urlsafe(18)
            with self._pending_task_actions_lock:
                cutoff = time.monotonic() - _TASK_PREVIEW_LIFETIME_SECONDS
                for key, pending in tuple(self._pending_task_actions.items()):
                    if pending.created_at < cutoff:
                        del self._pending_task_actions[key]
                self._pending_task_actions[preview_id] = _PendingTaskAction(session, task_id, action, dict(arguments), fingerprint, time.monotonic())
            return self._json_response({"preview": {"id": preview_id, "task": task_id, "action": action, "arguments": arguments,
                                                    "expires_in_seconds": _TASK_PREVIEW_LIFETIME_SECONDS}})
        # Taken out before any check, so a refused or concurrent apply uses the preview up too.
        with self._pending_task_actions_lock:
            pending = self._pending_task_actions.pop(str(payload.get("preview")), None)
        if (pending is None or time.monotonic() - pending.created_at > _TASK_PREVIEW_LIFETIME_SECONDS
                or not hmac.compare_digest(pending.session, session) or (pending.task_id, pending.action) != (task_id, action)
                or self._workbench_task_state(task_id, action) != pending.fingerprint):
            return self._json_error(HTTPStatus.CONFLICT, "This preview no longer matches the task. Preview the action again.")
        applied = self._workbench_task_action(task_id, action, pending.arguments, pending.fingerprint)
        if applied is None:
            return self._json_error(HTTPStatus.CONFLICT, "This preview no longer matches the task. Preview the action again.")
        return self._json_response({"applied": applied})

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
        if pending.action == "semantic-index":
            return self._json_response(
                {
                    "applied": {
                        "action": "semantic-index",
                        "job": self._start_semantic_index_rebuild(),
                        "message": "Hearth started a local semantic-index rebuild. You can keep using the interface while it runs.",
                    }
                }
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

    def _semantic_index_preview(self) -> _WebResponse:
        self._discard_expired_previews()
        health = self._service.collection_health()
        if health.semantic_index_status == "not configured":
            raise WebRequestError("Start Hearth with a local embedding model and index directory before building the semantic map.")
        with self._semantic_index_job_lock:
            if self._semantic_index_job is not None and self._semantic_index_job.status in {"running", "cancelling"}:
                raise WebRequestError("A local semantic-index rebuild is already running.")
        preview = self._create_preview("semantic-index", 0, {})
        return self._json_response(
            {
                "preview": {
                    **preview,
                    "message": (
                        f"Hearth will rebuild local embeddings from {health.chunk_count} evidence units. "
                        "Original files will not be read or changed beyond the existing imported evidence."
                    ),
                }
            }
        )

    def stop_semantic_index_rebuild(self) -> None:
        """Cancel an active rebuild and wait until it has stopped, cleaned up, and released the build lock (ADR-0038)."""
        with self._semantic_index_job_lock:
            self._stopping = True
        self.cancel_semantic_index_rebuild()
        if self._semantic_index_thread is not None and self._semantic_index_thread.is_alive():
            self._semantic_index_thread.join()
        with self._semantic_index_job_lock:
            # A claim with no rebuild left to release it, after an interrupt between claiming and the thread running.
            job = self._semantic_index_job
            if self._rebuild_claim is not None:
                if job is not None and job.status in {"running", "cancelling"}:
                    job.status = job.phase = "cancelled"
                self._release_rebuild("cancelled")

    def _claim_rebuild(self) -> None:
        """Own the record across processes, so only the backend whose rebuild runs ever writes it (ADR-0038)."""
        if self._rebuild_state is None:
            return
        self._rebuild_state.parent.mkdir(parents=True, exist_ok=True)
        claim = (self._rebuild_state.parent / "rebuild.lock").open("a")
        try:
            fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _write_rebuild_state(self._rebuild_state, "running")
        except BlockingIOError:
            claim.close()
            raise WebRequestError("Another Hearth backend is rebuilding the semantic index. Try again after it finishes.") from None
        except BaseException:
            claim.close()  # A start that fails keeps no claim, so the next one is not refused.
            raise
        self._rebuild_claim = claim

    def _release_rebuild(self, status: str) -> None:
        """Called under the job lock, so the next rebuild starts only after this one's final state is on disk."""
        if self._rebuild_claim is None:
            return
        try:
            _write_rebuild_state(self._rebuild_state, status)
        finally:
            self._rebuild_claim.close()
            self._rebuild_claim = None

    def _interrupted_rebuild(self) -> bool:
        """A rebuild recorded as running whose backend has gone, after a crash, a forced quit, or a restart of the Mac."""
        if self._rebuild_state is None or not self._rebuild_state.exists():
            return False
        with (self._rebuild_state.parent / "rebuild.lock").open("a") as claim:
            try:
                fcntl.flock(claim, fcntl.LOCK_SH | fcntl.LOCK_NB)  # The OS released the claim when its owner exited.
            except BlockingIOError:
                return False  # Its owner is still running.
            # Read while holding the lock, so an owner that finished meanwhile has already written its final status.
            return json.loads(self._rebuild_state.read_text(encoding="utf-8"))["status"] == "running"

    def cancel_semantic_index_rebuild(self) -> None:
        """Ask an active local rebuild to stop at its next small batch boundary."""
        with self._semantic_index_job_lock:
            if self._semantic_index_job is not None and self._semantic_index_job.status in {"running", "cancelling"}:
                self._semantic_index_job.cancellation_requested.set()
                self._semantic_index_job.status = "cancelling"

    def _start_semantic_index_rebuild(self) -> dict[str, Any]:
        health = self._service.collection_health()
        with self._semantic_index_job_lock:
            if self._stopping:
                raise WebRequestError("Hearth is stopping, so no new rebuild starts.")
            if self._semantic_index_job is not None and self._semantic_index_job.status in {"running", "cancelling"}:
                raise WebRequestError("A local semantic-index rebuild is already running.")
            self._claim_rebuild()  # Before the job exists, so a failed claim leaves no job that never runs.
            job = _SemanticIndexJob(
                total=health.chunk_count,
                completed=0,
                status="running",
                cancellation_requested=threading.Event(),
                started_at=time.monotonic(),
                cpu_started_at=time.process_time(),
            )
            self._semantic_index_job = job
        thread = threading.Thread(target=self._run_semantic_index_rebuild, args=(job,), daemon=True)
        self._semantic_index_thread = thread  # Before start(), so shutdown can always find a thread that did start.
        try:
            thread.start()
        except Exception:  # Raised before any thread exists, so nothing runs: drop the job and the claim.
            with self._semantic_index_job_lock:
                self._semantic_index_job = None
                self._release_rebuild("failed")
            raise
        except BaseException:  # An interrupt may land after the thread started; cancel it, and stopping cleans up.
            job.cancellation_requested.set()
            raise
        return self._semantic_index_job_payload()

    def _run_semantic_index_rebuild(self, job: _SemanticIndexJob) -> None:
        def on_progress(completed: int, total: int) -> None:
            with self._semantic_index_job_lock:
                if self._semantic_index_job is job:
                    job.completed = completed
                    job.total = total
                    job.phase = "finalizing derived index" if completed >= total else "embedding evidence"

        def on_warning(message: str) -> None:
            with self._semantic_index_job_lock:
                if self._semantic_index_job is job:
                    job.warning = message

        try:
            semantic_index_status = self._service.rebuild_semantic_index(
                on_progress=on_progress,
                is_cancelled=job.cancellation_requested.is_set,
                on_warning=on_warning,
            )
        except IndexBuildCancelled:
            with self._semantic_index_job_lock:
                if self._semantic_index_job is job:
                    job.status = "cancelled"
                    job.phase = "cancelled"
                    self._release_rebuild(job.status)
        except Exception as exc:
            with self._semantic_index_job_lock:
                if self._semantic_index_job is job:
                    job.status = "failed"
                    job.phase = "failed"
                    job.error = (
                        str(exc)
                        if isinstance(exc, (IndexBusy, IndexBuildStopped))
                        else "The local semantic-index rebuild stopped before completion."
                    )
                    self._release_rebuild(job.status)
        else:
            with self._semantic_index_job_lock:
                if self._semantic_index_job is job:
                    job.completed = job.total
                    job.status = "completed"
                    job.phase = "ready"
                    job.semantic_index_status = semantic_index_status
                    self._release_rebuild(job.status)

    def _cancel_semantic_index_rebuild(self) -> dict[str, Any]:
        with self._semantic_index_job_lock:
            job = self._semantic_index_job
            if job is None or job.status not in {"running", "cancelling"}:
                raise WebRequestError("No local semantic-index rebuild is running.")
            job.cancellation_requested.set()
            job.status = "cancelling"
            job.phase = "stopping after the current batch"
        return self._semantic_index_job_payload()

    def _semantic_index_job_payload(self) -> dict[str, Any]:
        with self._semantic_index_job_lock:
            job = self._semantic_index_job
            if job is None:
                return {"status": "interrupted" if self._interrupted_rebuild() else "idle", "completed": 0, "total": 0}
            elapsed_seconds = max(time.monotonic() - job.started_at, 0.0)
            cpu_seconds = max(time.process_time() - job.cpu_started_at, 0.0)
            throughput_per_minute = (job.completed / elapsed_seconds * 60) if elapsed_seconds and job.completed else 0.0
            return {
                "status": job.status,
                "completed": job.completed,
                "total": job.total,
                "phase": job.phase,
                "semantic_index_status": job.semantic_index_status,
                "error": job.error,
                "warning": job.warning,
                "benchmark": {
                    "elapsed_seconds": round(elapsed_seconds, 2),
                    "cpu_seconds": round(cpu_seconds, 2),
                    "peak_resident_memory_bytes": _process_peak_resident_memory_bytes(),
                    "evidence_units_per_minute": round(throughput_per_minute, 1),
                },
            }

    def _source_import_preview(self) -> _WebResponse:
        self._discard_expired_previews()
        plan = self._service.plan_source_import(self._source_roots)
        preview_id = secrets.token_urlsafe(18)
        self._pending_source_imports[preview_id] = _PendingSourceImport(plan, time.monotonic())
        return self._json_response(
            {
                "preview": {
                    "id": preview_id,
                    "action": "import sources",
                    "roots": [_source_root_payload(item) for item in plan.roots],
                    "candidates": [_source_candidate_payload(item) for item in plan.candidates[:20]],
                    "candidate_count": len(plan.candidates),
                    "additional_candidate_count": max(len(plan.candidates) - 20, 0),
                    "message": "No files have been imported. Review the eligible files, then approve this exact scan.",
                }
            }
        )

    def _apply_source_import(self, preview_id: str) -> _WebResponse:
        self._discard_expired_previews()
        pending = self._pending_source_imports.pop(preview_id, None)
        if pending is None:
            return self._json_error(
                HTTPStatus.CONFLICT,
                "This source preview is no longer available. Scan the connected folders again before importing.",
            )
        return self._json_response({"applied": {"action": "import sources", **_source_import_result_payload(self._service.import_source_plan(pending.plan))}})

    def _create_preview(self, action: str, document_id: int, arguments: Mapping[str, str]) -> dict[str, str]:
        preview_id = secrets.token_urlsafe(18)
        self._pending_actions[preview_id] = _PendingAction(action, document_id, arguments, time.monotonic())
        return {"id": preview_id, "action": action}

    def _discard_expired_previews(self) -> None:
        cutoff = time.monotonic() - _PREVIEW_LIFETIME_SECONDS
        for preview_id, pending in tuple(self._pending_actions.items()):
            if pending.created_at < cutoff:
                del self._pending_actions[preview_id]
        for preview_id, pending in tuple(self._pending_source_imports.items()):
            if pending.created_at < cutoff:
                del self._pending_source_imports[preview_id]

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
        **application: Any,  # HearthWebApplication's options, such as choose_file and the workbench callables.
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

    def serve_forever(self) -> None:
        self._serving.set()
        try:
            self._http_server.serve_forever()
        finally:
            self._serving.clear()

    def close(self) -> None:
        if self._serving.is_set():
            self._http_server.shutdown()  # First, so no request can start a rebuild after the wait below.
        self._http_server.server_close()
        self._application.stop_semantic_index_rebuild()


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
            limit = _MAX_ATTACHMENT_BODY_BYTES if re.fullmatch(r"/api/sessions/[^/]+/(?:send|queue)", route) else _MAX_REQUEST_BODY_BYTES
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


def _write_rebuild_state(path: Path, status: str) -> None:
    """Replace the record whole, so a reader never sees half of one."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"status": status, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}), encoding="utf-8")
    temporary.replace(path)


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


def _process_peak_resident_memory_bytes() -> int:
    """Return the peak resident size for the local Hearth process in bytes."""
    maximum = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(maximum if sys.platform == "darwin" else maximum * 1024)


def _document_id(raw_value: str) -> int:
    try:
        document_id = int(raw_value)
    except ValueError as exc:
        raise WebRequestError("The document ID is invalid.") from exc
    if document_id < 1:
        raise WebRequestError("The document ID is invalid.")
    return document_id


def _relationship_document_ids(raw_value: str) -> tuple[int, int]:
    parts = raw_value.split("/")
    if len(parts) != 2:
        raise WebRequestError("The relationship source IDs are invalid.")
    left_document_id, right_document_id = (_document_id(part) for part in parts)
    if left_document_id >= right_document_id:
        raise WebRequestError("The relationship source IDs are invalid.")
    return left_document_id, right_document_id


def _document_payload(document: ImportedDocument) -> dict[str, Any]:
    return {
        "id": document.id,
        "name": document.name,
        "page_count": document.page_count,
        "chunk_count": document.chunk_count,
        "ocr_page_count": document.ocr_page_count,
    }


def _summary_payload(summary: ImportSummary) -> dict[str, Any]:
    return {
        "document": _document_payload(summary.document),
        "semantic_index_status": summary.semantic_index_status,
        "ocr_artifact_status": summary.ocr_artifact_status,
    }


def _source_root_payload(root: SourceRoot) -> dict[str, Any]:
    return {
        "name": root.name,
        "status": root.status,
        "candidate_count": root.candidate_count,
        "imported_count": root.imported_count,
    }


def _source_candidate_payload(candidate: SourceCandidate) -> dict[str, str]:
    return {"name": candidate.path.name, "source_root": candidate.source_root}


def _source_import_result_payload(result: SourceImportResult) -> dict[str, Any]:
    return {
        "imported": [_summary_payload(item) for item in result.imported],
        "failures": [{"name": item.name, "message": item.message} for item in result.failures],
        "message": (
            f"Imported {len(result.imported)} files."
            if not result.failures
            else f"Imported {len(result.imported)} files. {len(result.failures)} files need review."
        ),
    }


def _health_payload(health: CollectionHealth) -> dict[str, Any]:
    return {
        "document_count": health.document_count,
        "page_count": health.page_count,
        "chunk_count": health.chunk_count,
        "ocr_page_count": health.ocr_page_count,
        "unavailable_source_count": health.unavailable_source_count,
        "changed_source_count": health.changed_source_count,
        "baseline_reindex_count": health.baseline_reindex_count,
        "semantic_index_status": health.semantic_index_status,
        "source_attention": [
            {"document_id": item.document_id, "document_name": item.document_name, "status": item.status}
            for item in health.source_attention
        ],
    }


def _collection_map_payload(service: HearthService) -> dict[str, Any]:
    """Expose only persisted document structure for the browser's relationship map.

    Matching section labels provide an honest, inspectable initial connection between
    documents. The map intentionally does not claim semantic similarity until the
    service has a dedicated, explainable relationship model.
    """

    documents = service.list_documents()
    semantic_relationships = service.document_relationships(limit=_MAP_RELATIONSHIP_LIMIT)
    clusters: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for document in documents:
        inspection = service.inspect_document(document.id)
        if inspection is None:
            continue
        document_cluster_ids: set[str] = set()
        for page in inspection.pages:
            section = page.section.strip() if page.section else "Unsectioned material"
            cluster_id = f"section:{section.casefold()}"
            cluster = clusters.setdefault(
                cluster_id,
                {"id": cluster_id, "label": section, "document_ids": set()},
            )
            cluster["document_ids"].add(document.id)
            document_cluster_ids.add(cluster_id)
        edges.extend(
            {"document_id": document.id, "cluster_id": cluster_id}
            for cluster_id in sorted(document_cluster_ids)
        )

    return {
        "documents": [_document_payload(document) for document in documents],
        "clusters": [
            {
                "id": cluster["id"],
                "label": cluster["label"],
                "document_count": len(cluster["document_ids"]),
            }
            for cluster in sorted(clusters.values(), key=lambda item: (item["label"].casefold(), item["id"]))
        ],
        "edges": edges,
        "semantic_edges": [
            {
                "left_document_id": relationship.left_chunk.document_id,
                "right_document_id": relationship.right_chunk.document_id,
                "score": round(relationship.score, 4),
            }
            for relationship in semantic_relationships
        ],
    }


def _relationship_payload(relationship: DocumentRelationship) -> dict[str, Any]:
    return {
        "left_document": {"id": relationship.left_chunk.document_id, "name": relationship.left_chunk.document_name},
        "right_document": {"id": relationship.right_chunk.document_id, "name": relationship.right_chunk.document_name},
        "score": round(relationship.score, 4),
        "evidence": [_relationship_evidence_payload(relationship.left_chunk), _relationship_evidence_payload(relationship.right_chunk)],
    }


def _relationship_evidence_payload(chunk: Chunk) -> dict[str, Any]:
    return {
        "document_id": chunk.document_id,
        "document_name": chunk.document_name,
        "page_number": chunk.page_number,
        "section": chunk.section,
        "chunk_id": chunk.id,
        "quote": chunk.text,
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
