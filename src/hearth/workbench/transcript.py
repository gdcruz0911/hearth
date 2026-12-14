"""A run's session as display items, read incrementally from its `events.jsonl` while the agent works.

Transcripts can hold recalled excerpts and file contents, so they are for the person's dashboard only, never the
supervisor's status summary (ADR-0033).
"""

from __future__ import annotations

import json

from . import runner

LIMIT = 256_000  # Bytes read per call; the page asks again from the returned offset.
TEXT = 20_000  # Characters kept per item.


def read(task_id: str, run: str, offset: int) -> dict | None:
    """Complete events of one run after `offset`, translated, with the next offset; None for an unknown task."""
    if not runner.TASK_ID.match(task_id) or offset < 0:
        raise ValueError("Unknown task or offset.")
    task_dir = runner._home() / "tasks" / task_id
    if not (task_dir / "task.json").is_file():
        return None
    task = runner._read(task_dir)
    record = next((item for item in task["runs"] if item.get("dir") == run), None)
    if record is None:
        raise ValueError("That run is not one of this task's runs.")  # Only recorded run folders are ever opened.
    path = task_dir / "runs" / run / "events.jsonl"
    chunk = b""
    if path.exists():
        with path.open("rb") as events:
            events.seek(offset)
            chunk = events.read(LIMIT)
    complete = chunk[: chunk.rfind(b"\n") + 1]  # A line still being written waits for the next call.
    items = [item for line in complete.decode("utf-8", errors="replace").splitlines() for item in _items(record["provider"], line)]
    return {"task": task_id, "run": run, "role": record["role"], "provider": record["provider"], "items": items,
            "offset": offset + len(complete), "finished": bool(record.get("finished")),
            **({"attachments": record["attachments"]} if record.get("attachments") else {})}


def diff(task_id: str) -> dict | None:
    """The task's saved diff for the person's dashboard, with its line counts; None for an unknown task."""
    if not runner.TASK_ID.match(task_id):
        raise ValueError("Unknown task.")
    task_dir = runner._home() / "tasks" / task_id
    if not (task_dir / "task.json").is_file():
        return None
    path = task_dir / "diff.patch"
    if not path.exists():
        return {"task": task_id, "diff": None, "added": 0, "removed": 0, "truncated": False}
    raw = path.read_bytes()
    lines = raw.decode("utf-8", errors="replace").splitlines()
    shown = raw[:runner.DIFF_LIMIT]
    shown = shown if len(raw) <= runner.DIFF_LIMIT else shown[: shown.rfind(b"\n") + 1]
    return {"task": task_id, "diff": shown.decode("utf-8", errors="replace"),
            "added": sum(line.startswith("+") and not line.startswith("+++") for line in lines),
            "removed": sum(line.startswith("-") and not line.startswith("---") for line in lines),
            "truncated": len(raw) > runner.DIFF_LIMIT}


def _items(provider: str, line: str) -> list[dict]:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return []
    if not isinstance(event, dict):
        return []
    found = {"claude": _claude, "codex": _codex, "antigravity": _antigravity}.get(provider, lambda event: [])(event)
    return [{**item, "text": _clip(item.get("text"))} for item in found]


def _strip_claude_media(event: dict) -> bool:
    """Claude's Read results duplicate image and PDF bytes. Keep the event and omit both payloads."""
    if event.get("type") != "user":
        return False
    changed = False
    result = event.get("tool_use_result")
    file = result.get("file") if isinstance(result, dict) else None
    if isinstance(file, dict) and "base64" in file:
        del file["base64"]
        changed = True
    message = event.get("message")
    parts = message.get("content") if isinstance(message, dict) else None
    for part in parts if isinstance(parts, list) else []:
        content = part.get("content") if isinstance(part, dict) and part.get("type") == "tool_result" else None
        for item in content if isinstance(content, list) else []:
            source = item.get("source") if isinstance(item, dict) else None
            if isinstance(source, dict) and source.get("type") == "base64" and "data" in source:
                del source["data"]
                changed = True
    return changed


def _claude(event: dict) -> list[dict]:
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        return [{"kind": "start", "text": f"Session started on {event.get('model') or 'an unreported model'}."}]
    if kind == "result":
        return [{"kind": "result", "text": event.get("result"), "error": bool(event.get("is_error"))}]
    if kind == "stream_event":  # --include-partial-messages: text as it arrives, replaced by the whole message when it lands.
        delta = (event.get("event") or {}).get("delta") or {}
        own = delta.get("type") == "text_delta" and delta.get("text") and not event.get("parent_tool_use_id")  # Never a subagent's draft.
        return [{"kind": "delta", "text": delta["text"]}] if own else []
    items = []
    # A subagent's events carry the tool call that started it; only the main agent's own text is the reply. A user event's text
    # is what a tool handed back, such as a loaded skill or a subagent's prompt, so it is shown as that tool's output.
    subagent = bool(event.get("parent_tool_use_id"))
    for part in ((event.get("message") or {}).get("content") or []) if kind in ("assistant", "user") else []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text":
            if kind == "assistant" and not subagent:
                items.append({"kind": "message", "text": part.get("text")})
            else:  # Shown under the tool that started it, without settling it: only that tool's own result does.
                items.append({"kind": "output", "text": part.get("text"), "for": event.get("parent_tool_use_id"), "note": True})
        elif part.get("type") == "tool_use":
            arguments = part.get("input") or {}
            items.append({"kind": "tool", "tool": part.get("name"), "id": part.get("id"), "subagent": subagent,
                          "text": arguments.get("command") or arguments.get("file_path") or arguments.get("description") or json.dumps(arguments)})
        elif part.get("type") == "tool_result":
            content = part.get("content")
            if isinstance(content, list):
                content = "\n".join(piece.get("text", "") for piece in content if isinstance(piece, dict))
            items.append({"kind": "output", "text": content, "for": part.get("tool_use_id"), "error": bool(part.get("is_error"))})
    return items


def _codex(event: dict) -> list[dict]:
    kind, item = event.get("type"), event.get("item") or {}
    if kind == "thread.started":
        return [{"kind": "start", "text": "Session started."}]
    if kind in ("turn.failed", "error"):
        error = event.get("error") or {}
        return [{"kind": "error", "text": error.get("message") if isinstance(error, dict) else event.get("message")}]
    if item.get("type") == "command_execution":
        if kind == "item.started":
            return [{"kind": "tool", "tool": "shell", "text": item.get("command")}]
        if kind == "item.completed":
            return [{"kind": "output", "text": item.get("aggregated_output"), "exit_code": item.get("exit_code"),
                     "error": item.get("exit_code") not in (0, None)}]
    if kind == "item.completed" and item.get("type") == "agent_message":
        return [{"kind": "message", "text": item.get("text")}]
    if kind == "item.completed" and item.get("type") == "file_change":
        changes = item.get("changes") or []
        return [{"kind": "tool", "tool": "edit", "text": ", ".join(str(change.get("path")) for change in changes if isinstance(change, dict))}]
    return []


def _antigravity(event: dict) -> list[dict]:
    kind = event.get("event")
    if kind == "init":
        return [{"kind": "start", "text": "Session started."}]
    if kind == "result":
        outcome = event.get("result") or {}
        return [{"kind": "result", "text": outcome.get("response"), "error": outcome.get("status") != "SUCCESS"}]
    step = event.get("step_update") or {}
    if kind != "step_update":
        return []
    if step.get("step_type") == "agent_response" and step.get("text_delta"):
        # agy sends a reply only as pieces, the last on the step's DONE (agy 1.5.28); `end` tells the page the reply is whole. In the
        # 24 probe streams a step with text always ended on a DONE with text; a DONE without text was a thinking-only step.
        return [{"kind": "delta", "text": step["text_delta"], **({"end": True} if step.get("state") == "DONE" else {})}]
    if step.get("step_type") == "tool":
        info = step.get("tool_info") or {}
        if step.get("state") == "ACTIVE":
            return [{"kind": "tool", "tool": step.get("tool_name"), "text": json.dumps(info.get("parameters") or {})}]
        if step.get("state") == "DONE":
            return [{"kind": "output", "text": info.get("output")}]
        if step.get("state") == "ERROR":  # A refused or failed tool, such as a denied command.
            error = info.get("error") if isinstance(info.get("error"), dict) else {}
            return [{"kind": "output", "text": error.get("message") or "The tool failed.", "error": True}]
    return []


def _clip(text: object) -> str:
    text = "" if text is None else str(text)
    return text if len(text) <= TEXT else text[:TEXT] + f"\n[{len(text) - TEXT} more characters in the run's events.jsonl]"
