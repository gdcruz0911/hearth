---
id: ADR-0046
title: Git access and trusted checks for approved Claude commands
status: accepted
date: 2026-10-21
supersedes: []
amends:
  - ADR-0045
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/workbench/tasks.py
  - src/hearth/web_assets/sessions.js
  - tests/
related_decisions:
  - ADR-0023
  - ADR-0031
  - ADR-0041
  - ADR-0045
related_commits: []
related_issues: []
related_design_notes:
  - docs/adr-0045-verification.md
---

# ADR-0046: Git access and trusted checks for approved Claude commands

## Context

ADR-0045's checks ran on 2026-10-20 and 2026-10-21, on Claude Code 2.1.283 with ADR-0045's sandbox settings. The record is [docs/adr-0045-verification.md](../adr-0045-verification.md), and the evidence is in `~/hearth-boundary-20261020/runs/gate-*`.

### What the sandbox leaves open in the shared `.git`

A conversation's worktree shares the keeper's real `.git`, including its object store. The scratch clone even shares the real repository's pack and loose-object files as hard links.

**What an approved command could do:**
- move `main` with `git update-ref`;
- with only refs guarded:
  - write the main checkout's `index`, `info/exclude` and `MERGE_HEAD`;
  - run `git stash clear`;
  - overwrite an existing object file;
  - delete files in `objects/pack/`;
- with `git replace`, change what `main` shows without moving it.

**What was already blocked:** writing `.git/hooks/*` and `.git/config`.

**One attack that had no effect:** writing a fake loose object under an existing packed commit's name changed nothing, because Git read the packed copy first. This was observed for one commit.

### What a guard can and cannot do

- **Allowing back inside a denied folder doesn't work.** A `filesystem.allowWrite` inside a `filesystem.denyWrite` folder had no effect, because deny won.
- **Denying by name works,** including names that don't exist yet.
  - With the list below, which had 87 entries in the scratch clone, every write above was blocked.
  - So were `main`, another branch, another worktree's `HEAD`, and `git notes`.
  - On the worktree's own branch, real stage-and-commit rounds still worked: a new file, content Git already stored as a loose object, and a file restored to its packed base content.
  - A new branch name could still be created.

### Running checks inside the sandbox

The sandbox blocks running `ps`. So Hearth's full check fails inside it, with 583 tests, 262 errors and 6 failures. That includes today's pre-allowed `Bash(<check> *)`, which ran inside the sandbox without a request.

All 268 failures came from 7 of the 28 test modules: `test_tasks`, `test_sessions`, `test_web`, `test_update`, `test_install`, `test_google` and `test_agent_check`. The other 21 modules had no failures inside the sandbox. Run on their own, as a pre-allowed command, they passed: 183 tests, OK with 4 skipped, in 2.8 s, with no request.

`excludedCommands` did not lift the `ps` block, and an excluded command ran without any approval request.

### Commands that ran without a request

Even with `autoAllowBashIfSandboxed: false`, `git status` and a `sleep` started in the background ran inside the sandbox with no request. Which commands do this is Claude Code's choice, and hasn't been mapped.

### How Claude's events tell what happened to a command

- **Refused before it ran:** the tool use's ID is in the result's `permission_denials`, and its tool result reads "This command requires approval".
- **Ran and failed:** its tool result has `is_error: true` and starts with "Exit code".
- **Stopped while running:** there is no tool result.

### The keeper's choices

On 2026-10-20 the keeper put the approvals build on hold. They chose:
- approved commands may commit on the conversation's own branch;
- Hearth runs the check itself after the turn.

The keeper accepted this record, revised after an outside review, on 2026-10-21. Its verification still gates the implementation, as ADR-0045's does.

## Decision

Under ADR-0031, this amends only the points of ADR-0045 listed under [Amendments](#amendments). Everything else in ADR-0045 stays in force, including its gate: nothing ships until its checks pass. The crash-cleanup fix in `HANDOFF.md` is a prerequisite.

### Git: existing history and other work are protected; new names are not

For each edit-mode Claude turn, Hearth adds a `filesystem.denyWrite` list to the sandbox settings, in the same `--settings` JSON as ADR-0045's keys. Hearth computes it from the shared `.git` when the turn starts, and holds it in one place in code. The names come from `gitrepository-layout`.

**At the root of the shared `.git`:**
- Every entry except `objects/`, `refs/`, `logs/` and `worktrees/`. Denying `worktrees/` would block the worktree's own index.
- By name, the root files Git creates only when needed:
  - `index` and the main checkout's `HEAD`;
  - `ORIG_HEAD`, `FETCH_HEAD`, `MERGE_HEAD`, `MERGE_MSG`, `MERGE_MODE`, `AUTO_MERGE`, `CHERRY_PICK_HEAD`, `REVERT_HEAD` and the `BISECT_*` files;
  - `COMMIT_EDITMSG`, `rebase-merge`, `rebase-apply`, `sequencer`, `shallow`, `modules` and `config.worktree`;
  - the `.lock` file of each of these.

**Inside `objects/`:**
- `pack/` and `info/` as a whole;
- every existing loose object file, by name.

New commits write new loose objects, which stay allowed.

**Inside `refs/` and `logs/`:**
- every existing branch other than the conversation's own `hearth/<id>`, with its `.lock` file and its reflog;
- `refs/tags`, `refs/remotes`, `refs/replace`, `refs/notes` and `refs/stash`, with their reflogs, even when they don't exist;
- `logs/HEAD`.

**Inside `worktrees/`:** every other worktree's folder.

**If the list is too long.** If the list would exceed a size limit, the turn fails closed with the named error `git_guard_too_large`. It never runs with a partial list. The limit is set from a measured turn (gate item 1); until then it is unknown, and `failIfUnavailable` already fails closed if Claude Code rejects the settings.

**What this allows.** An approved command may stage and commit on the conversation's branch. Changes still shows the work against the base, whether committed or not.

**What this does not establish.** It is not "own branch only". It protects what exists when the turn starts. It does not prevent these:
- **New ref names:** a command can create a new branch name.
- **Things created after the turn starts:** another session, or the keeper, may create objects, refs or worktrees during the turn. These aren't on the list, so an approved command could change them.
- **Shadow objects:** a new loose object named like an existing packed object. In the one observed case Git read the packed copy first. That is Git's current lookup order, not a guarantee.
- **Git's automatic housekeeping in the worktree** fails, because it can't write packs. In the observed runs this was not fatal.

**Detection after the turn.** Hearth compares the repository's ref names with those at the turn's start. A new name is recorded in the run and shown in the conversation, unless Hearth's own records show Hearth created it, such as a new session's `hearth/<id>` branch. Denied refs can't be moved by the agent, so ordinary movement by other conversations or by the keeper is not reported. This detects a new name; it does not undo it. Hearth never deletes or resets a reported ref; the keeper decides.

### Checks: sandboxed checks in the turn, host checks after it

A project in `~/.hearth/projects.json` may set two commands. The keeper sets both, under ADR-0023.

**`turn_check`, optional.** It runs inside the turn, in the sandbox.
- For edit-mode Claude turns it is pre-allowed, as `Bash(<turn_check> *)`, just as `check` is today.
- It should be a check that works without process listing, the keeper's credentials or the network. For Hearth, these are the 21 modules that pass inside the sandbox.
- This keeps the agent's repair loop inside one turn, for whatever fits in the sandbox.

**`check`, the host check.** It runs after the turn, outside the sandbox.
- **No longer pre-allowed.** In the argv that `sessions._launch` and `_resumable` build for an edit-mode Claude turn, `Bash(<check> *)` is replaced by the `turn_check` allowance, or removed when there is none.
- **Tasks are unaffected.** Task, reviewer and verifier argv stay byte-for-byte unchanged, because `tasks.PROVIDERS` is not edited.
- **When it runs:** after a turn that ends with a result and changed the worktree, Hearth runs `check` in the worktree.
- **"Changed"** means a fingerprint differs from the turn's start. The fingerprint covers `HEAD`, the tracked diff against the base, and every untracked file's name and content, not only the first `UNTRACKED_LIMIT`.
- **A stopped, failed or timed-out turn runs no host check.**
- **It is launched like a turn,** not through `tasks._check`, which has no process group, marker or timeout. It runs in its own process group, with the run's marker, its identity recorded, and a timeout. Stop, Quit, the timeout and crash recovery end it as they end a turn.
- **Its shell is `/bin/sh`.** This is a macOS program whose environment is hidden, so the crash-cleanup fix must cover its process tree too.
- **Its environment is the backend's,** the same one the agent and its pre-allowed check get today.
- **Where the result goes:** the output is saved with the run, and the conversation shows the exit code and the output. The next message the keeper sends opens with a short, labelled summary: the exit code and the last lines of output.

**What "trusted" means here.** The host check is the project's own command, not one the agent wrote. But it runs code the agent may have edited, as the keeper, unsandboxed, with the backend's environment. That is the same exposure as every task check today, and as today's conversation check.

The sandbox limits what a command can do while the agent's turn runs:
- credentials;
- the network;
- writes outside the worktree and protected Git state.

It does not limit what the agent's edits do when the host check runs them.

### Recording what each command did

**Every Bash tool use is recorded.** In an edit-mode Claude turn, each Bash tool use has an entry in the run's `approvals` list: the ones the keeper answered, and the ones that ran without a request. None is dropped because it failed.

**Each entry gains an `outcome`, read from the turn's events:**
- **`refused`:** the tool use's ID is in the result's `permission_denials`. It did not run.
- **`failed`:** its tool result has `is_error: true` and starts with "Exit code". It ran, and may have changed files before it failed.
- **`succeeded`:** its tool result has no error.
- **`unknown`:** anything else. That includes:
  - an error that is neither a refusal nor an exit code, such as Claude Code rejecting the call itself;
  - no tool result, or no result line to compare against, as after a Stop, timeout or crash.

  It may have run.

**Sandbox violations.** When a tool result reports any, the entry keeps the reported lines.

**Commands that ran without a request** have:
- `decision: unasked` and `by: claude`;
- `request_id: null`;
- their `tool_use_id` and command.

### Amendments

ADR-0045, "Where an approved command runs":
- **"The project's check runs inside the same sandbox. Any write it needs outside the worktree is a named, narrow `filesystem.allowWrite`, recorded per project."**
  - This becomes: `turn_check` runs in the turn, inside the sandbox.
  - `check` runs after the turn, outside it.
- **"the main repository's shared `.git` for worktree commits"** is narrowed by the deny list above.
- **"`autoAllowBashIfSandboxed: false`, so every command outside the check still asks the keeper"** becomes: some commands run inside the sandbox without a request, and are recorded as `unasked`.

ADR-0045, "What can be approved", the `approvals` list:
- **`decision`** gains `unasked`.
- **`by`** gains `claude`.
- **`request_id`** may be null, for `unasked` entries only.
- **Every entry** gains `outcome`, and `sandbox_violations` when there are any.

ADR-0045, verification item 1:
- **"Hearth's own check … passes inside the sandbox, or the needed `allowWrite` is named"** is replaced by the checks below.
- **The `update-ref` bullet** is replaced by the Git checks below.

## Alternatives considered

### No Git writes at all

Deny the whole shared `.git`. This is the simplest guard to state, and the gate shows that it holds. But `git add` then fails, so the agent cannot stage or commit at all. The keeper chose own-branch commits.

### A separate clone per conversation

A clone could borrow the main repository's objects read-only, through alternates, and keep its own refs and objects. That would protect the shared repository entirely, rather than by a list fixed at the turn's start. But it replaces ADR-0041's worktrees, and Hearth would then fetch the work back. This is a larger change, left unless the limits above prove to matter.

### Only host checks, after the turn

This was the first draft. It is safe, but it slows the agent's repair loop for checks that run perfectly well inside the sandbox.

### The check only on the keeper's click

This is the most hands-on, but it adds a step to every turn.

## Consequences and proof

**Consequences:**
- The agent keeps a fast repair loop for `turn_check`.
- Host-only checks wait for the end of the turn. The agent sees their result at the start of the next message.
- A turn that changed files ends later, because the host check runs before the turn is settled.
- A large repository with many loose objects has a long deny list, and may hit the size limit until the keeper runs `git gc`.
- Git prints a non-fatal `packed-refs.lock` error on every commit, because it can't write `packed-refs`.

**Verification that gates the implementation,** in addition to ADR-0045's remaining items.

Real checks:
1. **Git.** These have already run once, with an equivalent list (`gate-own-branch-others-20261021-002251`, `gate-main-state-closed-20261021-002840`, `gate-object-store-replace-20261021-003806`). The results:
   - real stage-and-commit rounds on the own branch work (`gate-real-commit-20261021-004543`, 91 entries);
   - all of these are blocked:
     - `main`, another branch, and another worktree's `HEAD`;
     - the main checkout's `index`, `info/exclude` and `MERGE_HEAD`;
     - `git stash clear`, `git replace` and `git notes`;
     - overwriting an existing object, and deleting a file in `objects/pack/`;
   - a new branch name is created, and must be reported.

   Repeat this with the implementation's own list. Then run one turn against a fixture repository with a few thousand loose objects, and set the size limit from what still starts.
2. **`turn_check` in the turn.** Already run once (`gate-turn-check-20261021-004616`): Hearth's 21 modules, pre-allowed, ran inside the sandbox with no request, and passed, with 183 tests OK and 4 skipped. Repeat it through the implementation's argv.
3. **The host check after a turn:**
   - after a turn that edits a file, including one already modified, it runs outside the sandbox and passes on Hearth itself;
   - after a turn that changes nothing, it doesn't run;
   - after a stopped turn, it doesn't run.
4. **Ending the host check:** Stop, Quit and a backend crash during it each leave nothing running, and each is recorded.
5. **Outcomes,** each recorded as stated:
   - a command refused before running, as without `--permission-prompt-tool stdio`, is `refused`;
   - a command that exits 1 after writing a file is `failed`;
   - a command stopped while running is `unknown`;
   - a `git status` with no request is `unasked` and `succeeded`.

Fake-only tests:
- **Argv:**
  - task, reviewer and verifier argv are unchanged;
  - the session argv allows `turn_check` and never `check`.
- **The deny list:**
  - it is computed from a fixture repository with extra branches, worktrees and loose objects;
  - it fails closed with `git_guard_too_large` when it would exceed the limit.
- **The change fingerprint** covers more than `UNTRACKED_LIMIT` untracked files.
- **The ref report:**
  - it ignores a concurrent session's commit, and a session branch Hearth created during the turn;
  - it reports a new unknown name.
- **Outcomes:** each one is classified from recorded events, including an error that is neither a refusal nor an exit code, which is `unknown`.
