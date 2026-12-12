---
id: ADR-0047
title: Checks for Codex conversations
status: accepted
date: 2026-10-23
supersedes: []
amends: []
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/workbench/tasks.py
  - src/hearth/web_assets/sessions.js
  - tests/
related_decisions:
  - ADR-0023
  - ADR-0024
  - ADR-0041
  - ADR-0045
  - ADR-0046
related_commits: []
related_issues: []
related_design_notes:
  - docs/adr-0045-verification.md
---

# ADR-0047: Checks for Codex conversations

## Context

An edit-mode Codex conversation runs every command in Codex's `workspace-write` sandbox: `--sandbox workspace-write`, with Codex's approval policy `never`. Codex has no per-command allowance like Claude's `--allowedTools`, so the project's check runs in that sandbox too.

### The check can't pass there

The sandbox blocks running `ps` and binding local sockets. So, in the `hearth` project, a Codex conversation's check always fails.

**What was measured on 2026-10-23,** in the conversation's own worktree, with its `CODEX_HOME`, and the agents off PATH:
- **The full check, under `codex sandbox -P :workspace`:** 583 tests, `FAILED (failures=7, errors=262, skipped=4)`.
  - 214 errors are `PermissionError: … 'ps'`.
  - 22 come from `socket.bind`.
  - The rest are knock-on failures.
  - They span `test_tasks`, `test_sessions`, `test_web`, `test_update`, `test_google`, `test_install` and `test_agent_check`.
- **Earlier releases did the same,** going by the task records:
  - `v0.5.0` (2026-10-18): `FAILED (failures=3, errors=241, skipped=4)`, with `PermissionError: … 'ps'`;
  - `v0.5.1` (2026-10-20): the installed-app check printed the same `E.FF…` before quitting ended it.
- **ADR-0046's 21 sandbox-safe modules,** under the same profile: 183 tests, OK with 4 skipped, in 3.6 s.
  - It was measured with `-P :workspace`, which was not confirmed to match `--sandbox workspace-write` exactly. The full check's failures match the app's.
  - It was measured on the branch of #110. `test_tools` is one of the 21, and on `main` it still imports MLX for real. Inside a sandbox that import aborts, and macOS shows a crash dialog, although the test passes.

So Codex can't confirm its own changes. Claude's pre-allowed check runs outside any sandbox today, so it passes.

### What Codex is told today

Nothing about checks. Its argv sets `project_doc_max_bytes=0`, so it doesn't read `AGENTS.md`, and the keeper's message goes to it on stdin unchanged.

### What ADR-0046 already decided, for Claude

ADR-0046 split the check in two:
- an optional `turn_check`, set per project by the keeper, which runs in the turn, in the sandbox;
- the project's `check`, which Hearth runs after a turn that changed the worktree, outside the sandbox.

Its host check is specified in full: the change fingerprint, launching like a turn, the timeout, `/bin/sh`, the environment, and where the result goes. None of it is built yet. ADR-0046 sits behind ADR-0045's gate, so as written nothing of it ships before the Claude approvals build.

### The keeper's choices

The keeper accepted this record on 2026-10-23, with both recommendations:
- Codex is told through developer instructions if the gate confirms they work, and through the labelled note otherwise;
- the host check is built now, for Codex first.

## Decision

This adds checks to edit-mode Codex conversations. It changes no accepted ADR. Read-mode conversations, task runs, and Claude conversations are unchanged.

### `turn_check` in a Codex turn

The project's `turn_check` is the one ADR-0046 defines: the keeper sets it, under ADR-0023, and Hearth never writes it. For Hearth it is ADR-0046's 21 modules.

Codex can't be pre-allowed a command, because every command already runs in the sandbox. What it needs is to be told. Each edit-mode Codex turn is told, in Hearth's words:
- the `turn_check`, if the project has one, to run for its own checks;
- that Hearth runs the project's full `check` after the turn, outside the sandbox, because it may need what the sandbox doesn't allow (for Hearth, `ps` and local sockets);
- that the result comes with the keeper's next message.

**How Codex is told.** These are the options:
- **Codex's developer instructions.** The 0.163.0 program contains a `developer_instructions` setting. Whether `-c developer_instructions=…` reaches the model with `--ignore-user-config`, including on resumed turns, is not confirmed. If it works, Hearth adds nothing to the message for `turn_check`.
- **A labelled note on the message.** Hearth adds a short note, marked as Hearth's, before the keeper's message. The conversation shows the note as Hearth's, and the run's `message` field keeps the keeper's words unchanged.

The recommendation is developer instructions, if the gate confirms they work, and the note otherwise.

**What Hearth sends is saved before it is sent,** under ADR-0024. Today a turn's `prompt.md` holds only the keeper's message. With this record:
- `prompt.md` holds exactly what Hearth sends on stdin: any labelled note, the host-check summary, and the keeper's message;
- developer instructions, if used, are saved in the run's folder too;
- the run's `message` field still holds only the keeper's words.

Either way, Codex does not always get only the keeper's words. ADR-0046's host-check summary still opens the keeper's next message after a host check. Sending that summary through developer instructions too is open, and depends on the same confirmation.

### The host check after a Codex turn

After an edit-mode Codex turn, Hearth runs the project's `check` exactly as ADR-0046's "Checks" section specifies for Claude. That covers:
- when it runs, including the change fingerprint;
- that a stopped, failed or timed-out turn runs none;
- launching like a turn, with its group, marker, identity and timeout;
- `/bin/sh`, and the backend's environment;
- the saved output, the exit code shown in the conversation, and the labelled summary at the start of the keeper's next message.

Only what follows differs for Codex.

**This is new exposure for Codex conversations.** Today a Codex conversation runs nothing outside its sandbox. The host check runs code Codex may have edited, as the keeper, unsandboxed, with the backend's environment. That is the same exposure as every task check today, and as Claude's conversation check. But for Codex conversations it is new. The keeper choosing the command does not limit what edited tests can do when it runs them. Accepting this exposure is the main decision in this record.

**The conversation's commands note** shows the `turn_check` and says that the full check runs after the turn.

### Order and gate

This record has its own gate, below. It does not wait for ADR-0045's.

**The host check is built now, for Codex first.** This record's build creates it, and ADR-0046's later build reuses it.

Before this ships, #110 has to merge, so that `turn_check` never imports MLX.

## Alternatives considered

### Loosen Codex's sandbox

Allowing `ps` and local sockets would let the full check pass in the turn. Whether Codex has a setting that allows one program to run was not checked. Whether `sandbox_workspace_write.network_access` can allow local sockets without the internet was not checked either. Either way, this weakens what confines Codex.

### Skip tests when `ps` is blocked

This turns failures into passes without checking anything. It hides the gap instead of closing it.

### Tell the keeper to run the check themselves

This needs no code, but it adds a manual step to every Codex change, and it is easy to forget.

### Only the host check, no `turn_check`

This is safe, but it makes Codex wait for the end of the turn for any test result, and leaves its repair loop without tests.

## Consequences and proof

**Consequences:**
- **Codex gets a fast repair loop** for the 21 modules, and the full check's result at the start of the next message.
- **A turn that changed files ends later,** because the host check runs before the turn is settled.
- **Codex can still run the full check in the turn.** Nothing stops a command in its sandbox. If it does, it sees about 270 failures that the sandbox causes, and may try to "fix" or skip tests to chase them. The instructions reduce this, but can't prevent it. Changes and review still show any such edit.
- **Codex task runs keep the same problem.** Implementers and verifiers run the check in the same sandbox. That is a separate follow-up.

**Verification that gates the implementation:**

Real checks:
1. **`turn_check` in a real Codex edit turn.** Through the implementation's argv, the 21 modules run inside the turn's sandbox and pass, with no crash dialog.
2. **How Codex is told, on a fresh turn and then a resumed one.** Hearth starts and resumes Codex with different argv, so both are checked. In one conversation, a fresh turn that changes code, then a resumed turn after its host check, each show:
   - the chosen route reaches the model, with `--ignore-user-config`;
   - Codex runs `turn_check`, and not the full check (an observation, not a guarantee);
   - on the resumed turn, the previous host check's result reaches Codex.
3. **The host check after a Codex turn:**
   - after a turn that edits a file, it runs outside the sandbox and passes on Hearth itself;
   - after a turn that changes nothing, it doesn't run;
   - after a stopped turn, it doesn't run.
4. **Ending the host check:** Stop, Quit and a backend crash during it each leave nothing running, and each is recorded.

Fake-only tests:
- **Argv:** task, reviewer and verifier argv are unchanged. A Codex session's argv changes only by the instruction route, if any.
- **The message and the saved prompt:** the run's `message` field holds exactly what the keeper typed. `prompt.md` holds exactly what Hearth sent, including any note and the host-check summary, and developer instructions, if used, are saved in the run's folder.
- **The commands note** names `turn_check` when there is one, and doesn't when there isn't.
- **The host check** runs only after a changed, finished turn, and its summary opens the next message.
