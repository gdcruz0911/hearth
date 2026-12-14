# Provider CLI Notes

Hearth launches three official CLIs on the keeper's existing subscriptions.
This file records verified flags, quirks, and open gaps so we do not need formal ADRs when a CLI flag changes.

## Claude Code (`claude`)

- Runs with the keeper's own Claude setup (`~/.claude`), streaming structured JSON over stdio.
- **Read:** read and search the project folder without creating a worktree.
- **Edit (Guarded):** asks Hearth over stdio before running commands; approved commands respect the worktree git guard.
- **Full access:** runs commands and edits without per-command approval prompts.
- Usage windows (5-hour and weekly) are read from Hearth's own Claude runs and never block sending.
- **Attachments:** Claude's Read tool opened local text, images, and PDFs in a headless turn with exact per-file permission rules.
  Hearth strips the duplicate image and PDF payloads from its event log.

## Codex (`codex`)

- Model catalog comes from `codex debug models` (cached).
- **Read:** runs in a read-only sandbox in the project folder.
  Pass `--skip-git-repo-check` for direct sessions so plain directories work on both `exec` and `exec resume`.
- **Edit (Guarded):** runs inside Codex's own sandbox; after a turn that changes files, Hearth runs the project's check on the host and opens the next turn with the result.
- **Full access:** runs without sandbox restrictions.
- Usage windows are read from Codex's local session data and never block sending.
- **Attachments:** Codex accepts image files via `--image`.
  A read-only scratch run interpreted the image and read a PDF from its path using the installed `pdftotext` command.

## Gemini (`agy`, provider key `antigravity`)

Verified on `agy` 1.5.28 on 2026-12-10 and 2026-12-12 in scratch Git repos with the keeper's `~/.gemini/antigravity-cli/settings.json`.

- **Invocation:** `agy --input-format stream-json --output-format stream-json --print=` with one `{"event":"user","message":{"content":"..."}}` line on stdin, then stdin closed.
- **Resume:** pass `--conversation <id>`; an unknown ID exits 1 before starting.
- **Streaming:** reply text arrives as `text_delta` on `agent_response` steps, finishing on step `DONE`; no event reports which model actually answered.
- **Models & effort:** `agy models` prints `<id>\t<Display Name (Effort)>` lines (e.g., `gemini-4-neon-high`).
  Pass the base model ID with `--effort <level>` (`none`, `low`, `medium`, `high`, `xhigh`, `max`); passing an effort-suffixed ID alongside `--effort` fails before starting.
  The catalog also includes native Orchestrator IDs (no effort) and Claude IDs.
  A headless run with `--model gemini-pro-orchestrator-neon` and no `--effort` reported that ID in its init event and completed successfully.
- **Modes & permissions:**
  - **Read:** `--mode plan` plus Hearth `--settings` denying `command(*)` and `write_file(*)`.
    An explicit `write_file` attempt matched the deny rule, left the target absent, and the turn exited 0.
    agy can still write its own plan notes under `~/.gemini/antigravity-cli/brain/`.
  - **Edit (Guarded):** `--mode accept-edits` plus Hearth `--settings` denying all commands (`deny` beats any `allow` in the keeper's settings); Hearth runs the project check on the host after edits.
  - **Full access:** `--dangerously-skip-permissions` reported `always-proceed` and created the requested scratch file in a headless turn without prompting.
- **Attachments:** In Read mode, agy's `read_file` tool opened an image and a PDF from absolute paths outside the scratch repository.
- **Exit codes & stop:** `0` finished (even with refused tools), `1` run error or `SIGTERM` (`finished_reason: "interrupted"`), `2` flag error.
- **Unconfirmed:**
  - Whether a stopped turn's partial reply is preserved on `--conversation` resume.
  - Exit code `3` (streamed reply that later failed).
  - Base ID + `--effort` on models other than `gemini-4-neon` that list effort levels.
