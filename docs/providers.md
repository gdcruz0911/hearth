# Provider CLI Notes

Hearth launches three official CLIs on the keeper's existing subscriptions.
This file records verified flags, quirks, and open gaps so we do not need formal ADRs when a CLI flag changes.

## Claude Code (`claude`)

- Runs with the keeper's own Claude setup (`~/.claude`), streaming structured JSON over stdio.
- **Read:** read-only within the worktree.
- **Edit (Guarded):** asks Hearth over stdio before running commands; approved commands respect the worktree git guard.
- **Full access:** runs commands and edits without per-command approval prompts.
- Usage windows (5-hour and weekly) are read from Hearth's own Claude runs and never block sending.

## Codex (`codex`)

- Model catalog comes from `codex debug models` (cached).
- **Read:** read-only in the worktree.
- **Edit (Guarded):** runs inside Codex's own sandbox; after a turn that changes files, Hearth runs the project's check on the host and opens the next turn with the result.
- **Full access:** runs without sandbox restrictions.
- Usage windows are read from Codex's local session data and never block sending.

## Gemini (`agy`, provider key `antigravity`)

Verified on `agy` 1.5.28 on 2026-12-10 against a scratch Git repo with the keeper's `~/.gemini/antigravity-cli/settings.json`.

- **Invocation:** `agy --input-format stream-json --output-format stream-json --print=` with one JSON user line on stdin, then stdin closed.
- **Resume:** pass `--conversation <id>`; an unknown ID exits 1 before starting.
- **Streaming:** reply text arrives as `text_delta` on `agent_response` steps, finishing on step `DONE`; no event reports which model actually answered.
- **Models & effort:** `agy models` prints `<id>\t<Display Name (Effort)>` lines (e.g., `gemini-4-neon-high`).
  Pass the base model ID with `--effort <level>` (`none`, `low`, `medium`, `high`, `xhigh`, `max`); passing an effort-suffixed ID alongside `--effort` fails before starting.
  The catalog also includes native Orchestrator IDs (no effort) and Claude IDs.
- **Modes & permissions:**
  - **Read:** `--mode plan` plus Hearth `--settings` denying all commands and writes in the worktree (note: `agy` still writes its own plan notes under `~/.gemini/antigravity-cli/brain/`).
  - **Edit (Guarded):** `--mode accept-edits` plus Hearth `--settings` denying all commands (`deny` beats any `allow` in the keeper's settings); Hearth runs the project check on the host after edits.
  - **Full access:** `--dangerously-skip-permissions`.
- **Exit codes & stop:** `0` finished (even with refused tools), `1` run error or `SIGTERM` (`finished_reason: "interrupted"`), `2` flag error.
- **Unconfirmed (probe in Phase 1):**
  - `--dangerously-skip-permissions` in a real headless run.
  - Whether read-mode write deny holds against an explicit file-edit attempt under `--mode plan`.
  - Whether a stopped turn's partial reply is preserved on `--conversation` resume.
  - Exit code `3` (streamed reply that later failed).
  - Base ID + `--effort` on non-`gemini-4-neon` models and native Orchestrator IDs.
