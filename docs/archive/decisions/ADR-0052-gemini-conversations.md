---
id: ADR-0052
title: Gemini conversations
status: proposed
date: 2026-12-10
supersedes: []
amends: []
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/workbench/tasks.py
  - src/hearth/workbench/transcript.py
  - src/hearth/web_assets/sessions.js
  - src/hearth/web_assets/shell.js
  - src/hearth/web_assets/dashboard.html
  - tests/
related_decisions:
  - ADR-0041
  - ADR-0045
  - ADR-0047
  - ADR-0049
related_commits: []
related_issues: []
related_design_notes: []
---

# ADR-0052: Gemini conversations

## Context

Hearth conversations (ADR-0041) run Claude Code or Codex, one CLI per conversation, in the conversation's own worktree.
The keeper has Antigravity's CLI, `agy`, through Google AI Pro.
Tasks already run `agy` under the provider key `antigravity`, with `--mode accept-edits` to implement and `--mode plan` to review.

### What the probe found

All of this was measured on 2026-12-10 against agy 1.5.28, headless, in a scratch Git repository, with the keeper's own `~/.gemini/antigravity-cli/settings.json` in effect.
The full notes are in the shared session notes as `agy-probe-2026-12-10.md`.

**Streaming.**
- With `--input-format stream-json`, the message goes on stdin as one line, `{"event":"user","message":{"content":"..."}}`, and `--print=` must be given empty.
- The output is one JSON event per line: `init`, then `step_update` events, then `result`.
- Reply text arrives only as `text_delta` pieces on `agent_response` steps; the last piece comes on the step's DONE.
- The conversation's ID is on every event.
- No event names the model that answered.

**Model and effort.**
- `agy models` lists one id per model and effort, such as `gemini-4-neon-high`, with a display name such as "Gemini 4 Neon (High)".
- `--model gemini-4-neon --effort low` works; `--model gemini-4-neon-high --effort low` fails before starting.
- The list also has three Orchestrator ids with no effort, and Claude models.

**Permissions.** Headless, anything that would ask is refused.
- In agy's default mode, commands run unasked in agy's own sandbox, and its file tool created a file outside the workspace unasked.
- The keeper's own allow list (it includes `gh`, `agy`, and `git fetch`) lets those commands run outside the sandbox.
- A `deny` rule from `--settings` beats any `allow`; `deny: ["command(*)"]` refuses every command, sandboxed or not.
- `--mode accept-edits` edits and creates files in the workspace, and refused a new file in `$HOME`.
- `--mode plan` edited nothing it was asked to, and writes its plan into `~/.gemini/antigravity-cli/brain/`.
- `--dangerously-skip-permissions` was not probed.

**Resume and stop.**
- `--conversation <id>` continued the conversation and kept its ID; an unknown ID exits 1 before anything starts.
- agy runs each command in a process group of its own.
- Hearth's existing stop ended agy and the command it was running.
- On SIGTERM, agy exits 1 and writes a result whose `finished_reason` is "interrupted".

**Exit codes.** 0 for a finished turn, including one where tools were refused; 1 for run errors; 2 for flag errors.

## Decision

Hearth offers Gemini as a third conversation agent, through `agy`, under the existing provider key `antigravity`, shown as "Gemini".

**Every turn** runs `agy --input-format stream-json --output-format stream-json --print=`, with the message as one stdin line, then stdin closed.
A later turn adds `--conversation <id>`.
Gemini runs with the keeper's own agy setup, as Claude does in ADR-0049.

**Each mode:**
- **Read:** `--mode plan`, with Hearth's `--settings` denying every command and any write in the worktree.
- **Edit:** `--mode accept-edits`, with Hearth's `--settings` denying every command.
  After a turn that changes files, Hearth runs the project's check on the host, as for Codex (ADR-0047), and the next message opens with its result.
- **Full access:** `--dangerously-skip-permissions`.

**Models.** The menu lists agy's models from `agy models`, read and cached as Codex's catalog is.
Each model is listed once by its base id and display name, with the efforts agy offers for it; Hearth passes the base id with `--effort`.
Orchestrators and Claude models are left out: Claude models belong to Claude conversations.
A typed or configured id that names an effort is reduced to its base.
With no model configured, the first listed model is the default, since agy's own default may name an effort.

**Transcript.** Reply pieces show as they arrive and become one rendered message when the step is done; a refused tool shows as a failed step; agy's `denied_actions` show as the turn's refusals.

## Consequences

- An edit-mode Gemini conversation cannot run any command, including the project's tests.
  Hearth's check after the turn is the only check it gets.
- A sandboxed edit mode like Codex's is not possible today: agy's default mode writes outside the worktree unasked, the keeper's allow list escapes the sandbox, and Hearth's settings can only add rules.
- Read mode leaves agy's plan files in `~/.gemini/antigravity-cli/brain/`.
- Full access is unprobed; its first real turn is its probe.
- The turn's footer cannot say which model answered.
- agy's own tools include a browser, MCP calls, scheduling, and sending messages; which of these work headless in edit and read mode was not probed.
- Usage limits are not shown for Gemini: agy reports none Hearth can read.
- The keeper must add `antigravity` to a project's providers in `~/.hearth/projects.json` to offer Gemini there.

## Not confirmed

- Full access with `--dangerously-skip-permissions`.
- That the read-mode write deny holds against an actual edit attempt in plan mode.
- Whether a stopped turn's partial reply is kept in agy's conversation on resume.
- Exit code 3 (a reply that streamed then failed), from agy's changelog.
- Base id plus `--effort` was confirmed for `gemini-4-neon` only.
