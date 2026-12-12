---
id: ADR-0045
title: Approving or denying a Claude conversation's commands
status: accepted
date: 2026-10-20
supersedes: []
amends:
  - ADR-0025
  - ADR-0041
superseded_by: null
amended_by:
  - ADR-0046
  - ADR-0048
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/workbench/tasks.py
  - src/hearth/web.py
  - src/hearth/web_assets/sessions.js
  - tests/
related_decisions:
  - ADR-0023
  - ADR-0031
  - ADR-0037
  - ADR-0038
  - ADR-0044
related_commits: []
related_issues: []
related_design_notes:
  - docs/provider-boundary-evaluation.md
  - docs/workbench-next-plan.md
---

# ADR-0045: Approving or denying a Claude conversation's commands

## Context

In an edit-mode Claude conversation, Hearth allows only shell commands that start with the project's check (`--allowedTools "Bash(<check> *)"`).
Today `claude -p` denies every other command automatically, because nothing in a print-mode run can answer a permission prompt. The agent then asks the keeper to approve, and Hearth cannot (handoff, open follow-up).

The provider-boundary evaluation of 2026-10-20 ([docs/provider-boundary-evaluation.md](../provider-boundary-evaluation.md), evidence in `~/hearth-boundary-20261020/`) showed the following on Claude Code 2.1.283:
- The same unmodified `claude -p` binary, given `--input-format stream-json --permission-prompt-tool stdio`, sends each such prompt to its host as a `can_use_tool` control request.
- The host can answer allow or deny for that one request, and the turn continues.
- A denial and an approval both behaved correctly, the session resumed after a restart, and the account and plan limits were the keeper's own.

The keeper asked on 2026-10-20 for this decision:
- keep one agent process per turn and the existing cleanup and recovery guarantees;
- compare the documented Python Agent SDK with using its wire protocol directly, preferring the SDK unless there is a concrete incompatibility;
- limit the first implementation to approving or denying individual requests.

The keeper accepted this record on 2026-10-20, with three choices:
- approved commands run in Claude Code's sandbox;
- an unanswered request expires after 10 minutes;
- the verification below gates the implementation, not the acceptance.

## Decision

This amends only the points listed under [Amendments](#amendments), under ADR-0031. All other points of the named records remain in force.

### How Hearth talks to Claude in a conversation

**Where the new path applies.** It applies only when a session's provider is `claude` and its mode is `edit`.
Everything else keeps its current invocation and plumbing exactly:
- read-only conversations (mode `read`, built from `REVIEWERS`, with stdout written straight to `events.jsonl` and stdin closed at once);
- Codex conversations;
- unattended tasks, reviewers and verifiers.

Codex `app-server` needs its own decision.

**What changes in the argv.** Each such turn still runs one `claude -p` process with the session table's arguments, as `sessions._launch` and `_resumable` build them. `_resumable` adds `--input-format stream-json --permission-prompt-tool stdio`. The sandbox keys below are merged into the JSON that `tasks._claude_settings` already passes in `--settings`; there is no second settings flag.

**What does not change: the process lifetime.**
- It is started in its own process group with the run's `HEARTH_RUN` marker, and its pid and identity are recorded at launch.
- It is watched by `_wait`, stopped by `tasks._stop`, and recovered by `_settle` / `recover` as now.

**Within the turn:**
- Hearth sends one `initialize` control request, then the keeper's message as one stream-json user message.
- It keeps stdin open until the turn's `result` line, then closes stdin so the process exits.
- stdout becomes a pipe read by a new reader thread. The thread copies every line verbatim to the run's `events.jsonl`, flushing each line, so `parse_events` and `_settle` read the same raw events as today (ADR-0041's "retaining the raw events").
- The reader hands each `can_use_tool` request to the approval rules below.
- `_wait` joins the reader before `_settle`, so the last events are on disk when the turn is recorded.

Because stdout is now a pipe, a backend crash also cuts the CLI's output. The tail of that turn's events is lost, and the CLI may fail on its next write or keep running. Recovery still settles it by recorded identity and marker (proof item 6).

**Protocol.** Hearth speaks the protocol the official SDKs use, against the unmodified binary, with the keeper's own sign-in, as `claude -p` runs today. It does not use the Agent SDK package; [Alternatives](#alternatives-considered) gives the reasons.
The protocol is documented through the SDKs, not as a CLI contract, so Hearth fails closed when it drifts. The turn stops and is recorded as failed with the named error `claude_protocol_changed` when:
- the `initialize` reply is not a success within 30 seconds;
- a `can_use_tool` request lacks its `request_id`, `tool_name` or `input`;
- a control request of an unknown subtype arrives.

Any pending request is denied first.
Each turn records `claude_code_version` from `system/init`.
Hearth never falls back silently to the old invocation, because that would quietly remove the approvals the keeper expects.

### Where an approved command runs

ADR-0023's never-list holds "whatever is approved": no agent writes to the vault, the main checkout or another project, and no agent holds GitHub or SSH credentials.
So approved commands run in Claude Code's built-in sandbox (Seatbelt on macOS), configured in Hearth's `--settings` JSON:
- `sandbox.enabled: true`, with `failIfUnavailable: true` so a turn fails rather than runs unsandboxed;
- `allowUnsandboxedCommands: false`, so Claude's unsandboxed retry is ignored;
- `autoAllowBashIfSandboxed: false`, so every command outside the check still asks the keeper;
- `filesystem.denyRead` and `credentials` entries for `~/.ssh`, `~/.config/gh`, `~/.aws`, the Keychain files and similar paths, and `credentials.envVars` for token variables in the agent's environment.

The project's check runs inside the same sandbox. Any write it needs outside the worktree is a named, narrow `filesystem.allowWrite`, recorded per project.

Claude Code's documentation says the sandbox:
- limits writes to the working folder, a per-user temp folder, and the main repository's shared `.git` for worktree commits;
- sends network access through a proxy, which asks about hosts outside an allow-list.

None of this is verified on 2.1.283 yet. A network request is never shown to the keeper in this version; Hearth denies it by policy.
If any sandbox proof below fails, nothing ships, and the confinement question returns to the keeper.
Approval never falls back to running commands as the keeper.

### What can be approved

The first implementation offers exactly one choice per request: **Allow once** or **Deny**.
- **Only `Bash` requests reach the keeper.** Hearth refuses every other control request automatically and records the reason without showing it as a question. The reason is one of: a read or write outside the worktree, anything under `.git/` or `.claude/`, a network host, any other tool, or any other subtype.
- **An answer covers that single tool call**, identified by its `request_id` and `tool_use_id`. Allow returns `updatedInput` equal to the original input, byte for byte. Hearth never echoes `permission_suggestions`, never sends `updatedPermissions`, and never writes a permission rule to any settings file. A later identical command asks again.
- **The view shows the exact command, its working folder, Claude's description, and that it runs in the sandbox.**
- **Answering is a person-directed session action**, like send and stop (ADR-0041, ADR-0044): authenticated session, API credentials, server-origin check, no preview step, since the request itself is the preview. The request ID is the durable, retry-safe ID: a repeated answer returns the recorded decision and sends nothing twice.
- **Recording and sending happen in one locked step.** Under the conversation's `_task_lock`, Hearth checks that the answer is still accepted, records the decision, and writes the `control_response` to the CLI's stdin. Stop, Quit, expiry and the timeout set their own state under the same lock. So no allow can be written once a stop has begun, and no stop can begin between recording an allow and sending it. A decision that could not be delivered, because the process is gone, stays recorded with that note.

Each run record gains an `approvals` list. An entry has: `request_id`, `tool_use_id`, `tool`, `command`, `asked`, `decision` (`allowed`, `denied`, `expired`, `cancelled` or `refused`), `by` (`keeper`, `expiry`, `stop`, `quit`, `timeout`, `crash` or `policy`), `reason`, and `decided`.
This extends ADR-0041's run record only by that list; the task record format version moves forward if the reader needs it.

### When an answer is refused, and what cancels a pending request

Hearth accepts an answer only while all of these hold: the turn is that conversation's last, unfinished run; this backend holds it in `_active`; the run is not marked `stopping`; and the request is still pending. Otherwise the request returns its recorded state with HTTP 409.

| Event | What happens to a pending request | What happens to the turn |
|---|---|---|
| Keeper denies | Recorded `denied`; deny sent with a fixed message ("The keeper declined this command.") | Continues; Claude sees the refusal |
| No answer within 10 minutes | Recorded `expired, by: expiry`; deny sent ("Nobody answered in time.") | Continues |
| Stop | Marked `cancelled, by: stop` in the same locked step that sets `stopping` | Stopped by `tasks._stop`, unchanged; no interrupt is sent in this version |
| Quit | `stop_all` marks each pending request `cancelled, by: quit` with `stopping`, then stops each turn as today | Stopped as today; recorded as stopped by quitting |
| Turn timeout (`TIMEOUT_SECONDS`) | `_wait` now sets `stopping: "timeout"` under the lock before it calls `_stop_turn`, which today it does without a mark; pending requests become `cancelled, by: timeout` | Stopped as today; time spent waiting counts toward the timeout |
| Backend crash | The CLI's stdin closes. Claude Code's headless documentation says it "cancels the prompt as soon as the input ends". At the next start, `recover()` marks the request `cancelled, by: crash` | `_settle` stops what is left by recorded identity and marker, and records it as interrupted, as today |
| CLI crash or exit | Recorded `cancelled, by: crash` when the reader reaches end of stream | Settled from its exit, as today |

A cancelled or expired request is never asked again, never approved later, and never replayed after a restart. ADR-0023's rules on no automatic retries apply.

### Amendments

- **ADR-0025, Consequences:** "Hearth cannot send a message into a run while it is working" no longer holds for Claude edit-mode conversation turns. Hearth sends approval answers into a running turn, and nothing else. "No SDK is used with subscription credentials" is unchanged and reaffirmed.
- **ADR-0041, Ordinary interaction:** the person-directed session actions gain "answering a pending command request, one at a time". ADR-0041's run record gains the `approvals` list.

## Alternatives considered

### The documented Python Agent SDK (`claude-agent-sdk`, 0.2.169 on `main`)

This is preferred in principle: a supported API with `can_use_tool`, `interrupt()` and typed messages. It was rejected for these concrete incompatibilities, each read from the SDK's source on 2026-10-20:

1. **It breaks the cleanup and recovery guarantees.**
   - `SubprocessCLITransport` starts the CLI with `anyio.open_process(...)` and no `start_new_session` or process group, so the CLI joins the backend's group.
   - `tasks._identity` returns the process's group and start time. `_stop_pid` treats a leader as the run only if that group equals its pid, so under the SDK that check fails. `_stop_leader`'s `os.killpg(pid, …)` then finds no group with that ID and gives up.
   - The agent itself would never be signalled; only marked work would be swept.
   - The process object is private (`self._process`), so Hearth cannot record the pid and identity at launch without reaching into internals.
   - A `cli_path` wrapper that starts a new session would work around this, but Hearth would then own launcher glue anyway. The Claude desktop app runs its CLI under a `disclaimer --pgroup` launcher (`~/hearth-boundary-20261020/claude-desktop-launcher-ps.txt`).
2. **It discards raw events.** The SDK's message parser builds `user`, `assistant` and `result` objects from named keys only, and skips unknown message types. ADR-0041 requires the raw events, and `parse_events` reads them.
3. **It conflicts with policy.**
   - ADR-0025 says "No SDK is used with subscription credentials".
   - Claude Code's legal page asks developers building on the Agent SDK to use API keys. The same page says Pro and Max limits assume "ordinary, individual usage of Claude Code and the Agent SDK", and permits an end user to sign in to the unmodified binary with their own plan.
   - So the binding rule here is the keeper's own ADR-0025, not a provider prohibition. The raw protocol does not get around it: Hearth would be driving the same unmodified binary with the keeper's own sign-in, as it does today.

Its further costs:
- `_find_cli` prefers the package's bundled binary unless `cli_path` is set.
- `anyio`, `mcp`, `jsonschema` and their transitive packages would enter the hashed `runtime.lock`.
- It brings an async runtime into a threaded backend.
- An `atexit` handler sends SIGTERM to its children, which would compete with `stop_all`.

The SDK's source remains the reference for the message shapes. If a future SDK version starts the CLI in its own group, exposes the pid and keeps raw messages, this choice should be revisited.

### Approved commands run as the keeper, unsandboxed

This avoids any sandbox incompatibility. But the approved command could reach the keeper's SSH keys, `gh` sign-in and Keychain, and change files anywhere, which would need an exception to ADR-0023. The keeper chose the sandbox.

### Keep `claude -p` text input and widen `--allowedTools` per project

The keeper would be deciding in advance rather than in the moment, and it does not answer the agent's request when it comes.

### Long-lived Claude processes per conversation

They were rejected for now by the evaluation: they would rewrite the ownership and recovery code slice 2 proved, add an idle memory cost, and buy nothing this decision needs.

### Send `interrupt` on Stop

The evaluation saw it end the command's Python processes. It is left out of this version, which is limited to approvals; Stop stays `tasks._stop`.

## Consequences and proof

The keeper can answer an agent's command request from the conversation instead of the agent stalling. Each answer is recorded and narrow, and cannot outlive the turn.
Hearth now holds the CLI's stdin and stdout for the whole turn, and depends on an SDK-documented protocol. A Claude Code update can therefore stop conversation turns with `claude_protocol_changed` until Hearth is updated, which is the intended fail-closed result.

**Verification that gates the implementation.** These are real Claude turns at low effort, in the scratch setup of the evaluation; each states what passing means. Items 2 to 6 run with the sandbox on, because it may add its own processes and change the process tree. The installed binary is 2.1.283, and the Claude desktop app bundles 2.1.304.

1. **The sandbox holds on 2.1.283.** With the settings above:
   - a command outside the check still raises `can_use_tool`;
   - an approved command cannot write outside the worktree;
   - it cannot read `~/.ssh`;
   - `gh auth token` fails, since `gh` keeps its token in the Keychain on macOS;
   - a network request to a host outside the allow-list is refused by Hearth's policy, and the record says how it arrived;
   - Claude's unsandboxed retry is refused;
   - `git update-ref refs/heads/main …` through the shared `.git` allowance is tested against ADR-0023's main-checkout rule, and blocked or refused;
   - Hearth's own check (`PYTHONPATH=src … unittest`) passes inside the sandbox, or the needed `allowWrite` is named.
2. **The shell wrapper, Stop.** On a stream-json turn running an approved long command, Hearth's real `tasks._stop`, imported from the scratch clone, leaves nothing. That covers the shell wrapper, any sandbox helper, the command, and a `setsid` child.
   The tree must be recorded by parent chain and process group from the agent's pid, not by command text. The evaluation missed the wrapper because it matched a nonce in truncated command lines.
3. **The shell wrapper, CLI crash.** After SIGKILL of the CLI, `tasks._stop_pid` plus `_sweep` by the recorded identity and marker leaves nothing. The wrapper is shown to carry `HEARTH_RUN`, since after a crash the marker is the only way to find it.
4. **Backend crash.**
   - Kill the backend while a command runs, and once more while a request is pending.
   - After restart, `recover()` leaves nothing running and records the turn as interrupted and the request as `cancelled, by: crash`.
   - Record what the CLI does when its stdout pipe breaks and its stdin ends.
5. **Read-only mode, on 2.1.283 and on 2.1.304.**
   - The read-mode argv and plumbing are byte-for-byte unchanged: the same templates, stdout written straight to the file, and stdin closed at once.
   - Record whether a read outside the worktree and an attempted Bash command are refused, and whether any control request appears. `--allowedTools Read Grep Glob` is unscoped, and from 2.1.302 a `-p` run with no permission mode starts in Manual mode, so "refused as today" is to be measured, not assumed.
   - If a read outside the worktree succeeds, that is a finding about today's read mode, recorded separately.
   - Decide whether read mode should add `--permission-prompts none`.
6. **Edit-mode policy.** A write to `.claude/settings.local.json` or `.git/config`, a write outside the worktree, and a read outside it each either reach Hearth and are refused by policy without being shown, or are refused by Claude Code before any request. The record says which.
7. **Pending requests.**
   - Stop while a request is pending: no allow is ever sent, the record says `cancelled, by: stop`, and nothing is left running.
   - Closing stdin while a request is pending: the CLI cancels the prompt and exits.
   - Expiry: the deny reaches the CLI and the turn continues to a result.
8. **Turn end.** After `result`, closing stdin ends the process within a few seconds. Also measure what happens when the agent started a background command: the headless documentation says `-p` waits up to 10 minutes for background work after stdin closes.
9. **Version drift.**
   - Run the `initialize` and `can_use_tool` gate against the Claude desktop app's bundled 2.1.304 binary.
   - Check whether `--permission-prompt-tool stdio` is required on top of the default `--permission-prompts host`, and whether `initialize` is required.
   - Record `claude_code_version` for each.

**Implementation tests, with fakes only.** No real agent is reachable from a test; a fake `claude` speaks the protocol. The tests cover:
- verbatim `events.jsonl`, with the reader joined before `_settle`;
- answer before and after Stop, a duplicate answer, an answer from a backend that does not own the turn, and an answer racing Stop under the lock;
- expiry, and the timeout's `by: timeout`;
- policy refusals for non-Bash tools, protected paths and network hosts;
- `updatedInput` identical to the input, and no `updatedPermissions`;
- malformed or unknown control requests, and a failed `initialize`, each giving `claude_protocol_changed`;
- Quit with a pending request;
- recovery marking a pending request cancelled;
- read-mode argv and plumbing unchanged;
- the sandbox keys present in the settings JSON for edit-mode Claude conversations only.

**Installed-app proof.** Run the repeat in `docs/release.md` with one approved and one denied command in a Claude conversation, and Stop while a request is pending, with the read-only watcher comparing process identities.

Accepting this design does not claim these checks passed.
