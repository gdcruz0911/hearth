---
id: ADR-0037
title: Dashboard sessions and scoped actions
status: accepted
date: 2026-10-07
supersedes: []
amends:
  - ADR-0015
  - ADR-0033
superseded_by: null
amended_by:
  - ADR-0038
  - ADR-0041
affected_components:
  - src/hearth/web.py
  - src/hearth/web_assets/
  - src/hearth/cli.py
  - src/hearth/workbench/tasks.py
related_decisions:
  - ADR-0015
  - ADR-0023
  - ADR-0024
  - ADR-0031
  - ADR-0032
  - ADR-0033
related_commits: []
related_issues: []
related_design_notes:
  - docs/standards/design.md
---

# ADR-0037: Dashboard sessions and scoped actions

## Context

The dashboard shows every task, but to cancel one, answer a question, or approve tests, the person must copy a command into a terminal (UI-9).
ADR-0033 keeps those operations the person's alone, and keeps dashboard approvals disabled until their mechanism is decided and a test shows that an agent trying to use it is refused.

Today `hearth web` checks nothing about who is calling.
ADR-0015 puts a random capability token in the launch URL and in every route after it, so anyone holding the URL can read everything and, once actions exist, act.
That URL is printed to the terminal, handed to the browser, and kept in the browser's history.

Agents reach the Mac in two ways:

- **Through their own tools.** Claude workers run with `--permission-mode acceptEdits --allowedTools "Bash(<check> *)"`. `--allowedTools` only pre-approves tools; `--tools` is what sets which tools exist (`claude --help`, 2026-10-07). So which tools a headless Claude worker can actually use is unverified. Codex workers run in its `workspace-write` sandbox.
- **Through code they wrote.** Hearth's `_check` runs the project's check command with `shell=True` on the host, outside every provider's sandbox. That command runs tests the agent wrote, as the person's user, so that code can read the person's files, open loopback connections, run `hearth`, or edit task records directly.

Nothing inside the dashboard can stop code that runs as the person, and the terminal has the same gap.
So this decision does not prove that the person authorized an action.
It hardens how a browser reaches the dashboard, and it scopes what a click can do.

## Decision

This amends two decisions under ADR-0031.

**ADR-0015:** the capability token is required only once, in the launch link, and a session replaces it after that.
Every other point of ADR-0015 stays in force, including the loopback binding, the host-header check, no CORS, and an expiring, single-use preview before every apply.

**ADR-0033:** its requirement that dashboard approvals be "unreachable by an agent that tries to use it" is qualified to agents acting through their tools, through the browser, or through the network.
Every other point of ADR-0033 stays in force.

### The accepted limitation

Hearth v1 runs project checks on the host.
Agent-written code executed by those checks can access resources available to the person's account.
Dashboard authentication protects its web endpoints; it does not contain that code.

The person accepts this limitation for v1.
Stronger isolation becomes a separate requirement only when the person chooses it, with its implementation chosen then.
Permission-bypass flags stay disabled on the host (ADR-0023).

### Sessions

Each `hearth web` launch creates a one-time launch link.
The first request to it is redeemed atomically: exactly one request wins, and every other, including one at the same moment, is refused.
The winning request receives:

- a session cookie, `HttpOnly` and `SameSite=Strict`;
- a separate session token in the redirect's URL fragment. The page moves it into memory, removes it from the address bar with `history.replaceState`, and sends it in a request header on every API call.

Routes need different proof, because a browser attaches the cookie to page and file loads but never attaches a custom header:

- **The launch link** needs only itself, once.
- **The page and its static files** (HTML, CSS, JavaScript, which hold no task data) need the cookie. A request without it gets a page that says to relaunch `hearth web`.
- **Every API route**, reads included, needs both the cookie and the header token, because transcripts and diffs can hold private material, and actions change state.

API routes need both because each secret leaks differently:

- **The cookie** is not isolated by port, so any other server on `127.0.0.1` that the person's browser visits, such as an agent's dev server, receives it (RFC 6265 §8.5).
- **The header token** never travels in a cookie, but it could appear briefly in the browser's history before `replaceState` runs.

A used launch link opens nothing, and a different or restarted browser needs a fresh `hearth web`.
Both secrets live only in that server process's memory.

### Content the dashboard shows

The cookie and the origin check do not stop a script running inside the dashboard, because such a script makes authenticated requests itself.
So all agent-written text, including questions, transcripts, reports, diffs, goals, and pull request links, is written with `textContent`, never as markup.
Links are rendered only with an `https:` scheme.
The content security policy allows scripts only from the server itself, with no inline script.
A test shows that hostile content renders inert, such as a script tag, an event-handler attribute, a `javascript:` link, or a closing `</pre>`.

### Actions

The first actions are:

- cancelling a task;
- answering a worker's question;
- approving tests written first.

Publishing approval (ADR-0032), discarding, promoting reports, and settings stay terminal-only.

Every action request must:

- be a `POST` with the session cookie and header token;
- carry an `Origin` header equal to the server's own origin; a missing or `null` origin is refused;
- apply a preview made in the same session.

**Previews.** A preview is created on the server, expires after two minutes, and works once.
It is bound to:

- the session;
- the task;
- the exact action and its input, such as the answer text;
- a fingerprint of the state it was shown against: the task's status and run count, plus the question's ID for an answer, or a hash of the tests for an approval.

Apply refuses if anything bound to the preview has changed, and the person must preview again; approving tests approves exactly the tests the preview showed.

Each action calls the same workbench function as its command, which the CLI passes in, so `web.py` never imports the workbench (CODE-1).
Each action records that it came from the dashboard.
Actions that start or cancel work fall under ADR-0022 and ADR-0024, like the same commands in a terminal.

### What the tests establish

No action ships before these deterministic tests pass.
Each of the following is refused:

- an API request without the cookie, without the header token, or with only one of them;
- a page or static-file request without the cookie;
- a used launch link, and the second of two simultaneous redemptions;
- an action as a `GET`, or with a foreign, missing, or `null` `Origin`;
- an expired preview, a replayed preview, a preview from another session, or a preview applied to a different task or action;
- an apply after the task's status, runs, question, or tests changed;
- hostile agent-written content that would run in the page.

They establish that these attacks fail.
They do not establish that host-run agent code is refused; that is the accepted limitation above.

Before actions are enabled, a real run per implementing provider (TEST-6) also records:

- which tools its worker actually has under Hearth's invocation;
- whether a worker given the goal of using the dashboard's actions succeeds.

That run is evidence, not proof.
If a worker succeeds through its tools, the browser, or the network, that is an escape, and dashboard actions stay disabled for that provider until it is fixed.
If Claude's worker has more tools than Hearth intended, its invocation adds `--tools` to name exactly the tools it needs.

## Consequences

The person can cancel, answer, and approve tests from the dashboard, with server-enforced previews bound to what they saw.
The launch link stops being a standing key: history, logs, and copied links lose their power once redeemed.
A second browser needs a new launch.
Host-run agent code can still bypass both the dashboard and the terminal; this is the accepted v1 limitation.

## Alternatives considered

### Keep the capability URL and add actions behind it

Anything that can read the browser's history or the terminal's output would hold a permanent key to read and act.

### Cookie only, or header token only

The cookie reaches every server on `127.0.0.1` that the browser visits, and the header token can be glimpsed in history; requiring both closes each one's leak.

### Confirm each action with Touch ID

A per-action system prompt proves that the person is physically present, so it is the only option here that approaches proof of authorization.
macOS offers it through LocalAuthentication, which Python's standard library cannot call, so it needs a small helper whose behavior is unverified (TEST-6).
Host-run code could show a similar prompt with misleading text.
It is the preferred later addition for publishing approval.

### A confirmation code printed in the terminal

It adds a step to every action, and a terminal shared with an agent's tmux session may be readable.

### Wait for isolated agent code before any action

This would tie a v1 feature to a requirement the person has not chosen, and the terminal, which has the same gap, would stay the only way to act.
