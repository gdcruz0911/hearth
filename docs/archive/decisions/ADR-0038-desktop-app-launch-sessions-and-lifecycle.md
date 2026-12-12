---
id: ADR-0038
title: Desktop app launch, sessions, and lifecycle
status: accepted
date: 2026-10-08
supersedes: []
amends:
  - ADR-0037
superseded_by: null
amended_by:
  - ADR-0040
  - ADR-0041
affected_components:
  - src/hearth/web.py
  - src/hearth/cli.py
  - desktop/
  - docs/workbench-plan.md
related_decisions:
  - ADR-0015
  - ADR-0023
  - ADR-0024
  - ADR-0025
  - ADR-0031
  - ADR-0037
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0038: Desktop app launch, sessions, and lifecycle

## Context

On 2026-10-08 the person chose to package v1 as an Electron desktop app around the existing dashboard and Python backend, with a TypeScript shell.
The plan requires a decision on launch, sessions, lifecycle, and installation before the shell is built.

ADR-0037 sets browser sessions for `hearth web`: a one-time launch link, an `HttpOnly` cookie, and a header token kept in page memory.
In a browser that means a reload ends the session.
A desktop shell owns both the window and the backend, so it can deliver credentials without a launch link and without handing the token to the page.

Hearth serves one person on one Mac.
On 2026-10-08 the person narrowed the first target to a locally installed Hearth on that Mac, and picked the lifecycle options below; they take effect when this decision is accepted.

## Decision

This amends ADR-0037 under ADR-0031, for the desktop app only.
`hearth web` in a browser keeps ADR-0037's sessions unchanged.

### What gets installed

The first target is Hearth installed on the person's Mac and opened from Finder.
Signing, notarization, public downloads, and Windows are optional later targets; each needs its own decision.
Publishing an installer is a new kind of outbound data under ADR-0024, even if it goes to the existing GitHub destination, so it needs an accepted decision first.

The app runs its backend from a managed Python environment under `~/Library/Application Support/Hearth/runtime/`:

- it holds a released, non-editable install of Hearth, never a link to the working checkout;
- its dependencies are pinned in a lockfile shipped with that release;
- it records the base interpreter's path and version, and the app refuses to start the backend if that interpreter has changed or is missing, saying so plainly.

Data stays where it lives today: `~/.hearth`, the knowledge profile and database, the index, and `~/Hearth`.
Installing, updating, or removing the app never moves or deletes it.
An update is a tested procedure:

- It refuses to start while any task is running, queued, or waiting, or while an index rebuild runs, and says which.
- It takes an exclusive maintenance lock under `~/.hearth` and holds it through backup, checks, migration, and switching. Every Hearth command and backend that writes, such as starting a task, importing, or changing settings, checks the lock first and refuses with a message while it is held, so nothing new starts after the first check.
- It stops the backend, then takes a consistent backup of the database, settings, and task records while the lock keeps them still.
- Before touching live data, the new backend checks that it can read every record format it finds, and that any migration it would run is one it knows; otherwise the update stops and nothing changes.
- It installs the new environment beside the old one and switches only after those checks pass and the new backend starts.
- If the update fails before the lock is released, it restores that backup automatically; no new work can exist yet, so nothing is lost.
- A rollback after the lock is released keeps the current data. It names what restoring the update's backup would erase, such as tasks, imports, and settings created since the update. It restores that older snapshot only after the person confirms, and saves the current data beside it first.

A backend that finds records newer than it understands refuses them instead of guessing.
No launch or update downloads a model or rebuilds an index.

### Starting the backend

The shell starts one backend as its child, bound to `127.0.0.1` on port 0.
Over a private pipe to the shell, the backend reports its port and two session secrets.
These secrets are never printed, logged, or written to disk.
The shell treats the backend as ready only after the backend proves it holds this launch's secrets: the shell sends a one-time challenge, and the backend's answer must be derived from the challenge and the handshake's secret.
An HTTP success alone is not enough, so a different service on that port is never trusted.
When the backend exits, the shell stops sending requests, removes the header hook, clears the session partition, and shows that the backend stopped; a restart makes new secrets and a new handshake.
A second launch of the app focuses the existing window instead of starting another backend.

### Sessions in the app

- **Cookie:** the shell sets the session cookie directly in a non-persistent Electron session partition, separate from Chrome's cookies and gone when the app quits. There is no launch link.
- **Header token:** a main-process request hook adds the token only to requests whose origin is exactly the owned backend and whose path is an API route. The page's JavaScript never receives the token.
- **Redirects:** a redirect to any other origin is blocked, so neither credential is forwarded.

Reloading the page keeps both credentials, because the shell holds them.
ADR-0037's other rules stay in force inside the app: every API route needs both credentials, every `POST` needs the server's own `Origin`, and every action needs a bound, single-use preview.

### What the window may load

The window loads only the owned backend's origin.
The shell enforces this with:

- Node integration off, context isolation on, and the renderer sandboxed, with no bridge that exposes files, shell commands, or credentials;
- navigation and redirects allowed only to that origin;
- new windows, frames, and webviews denied;
- network requests to any other origin cancelled;
- device permission requests, such as camera or microphone, denied.

An `https:` link the person clicks, such as a pull request, opens in their default browser, never in the app.
The dashboard's content security policy and `textContent`-only rendering remain, and ADR-0037's hostile-content test runs against the app too.

### Lifecycle

- **Closing the window:** the app and backend keep running in the Dock, and the Dock icon reopens the window on the same session. Polling and live transcripts stop while no window is open.
- **Quitting during an index rebuild:** a dialog says a rebuild is running and that quitting cancels it, leaving the current index as it was, and the person chooses Quit or Keep running. On Quit, the app waits until the rebuild has stopped, finished its cleanup, and released its build lock before it exits; today's `hearth web` shutdown only requests cancellation and does not wait, so this is new work.
- **Quitting with tasks running:** any task work the dashboard sets going, such as the loop that resumes after the person answers a question or approves tests (ADR-0037), runs as its own `hearth` process in its own process group, like work started in a terminal, so quitting the app does not end it. Starting new tasks from the dashboard is not an ADR-0037 action and would need its own decision, under the same rule. Cancelling stays an explicit action. A separate process is not proof on its own, so a test must show that the whole loop, including verification, review, and its receipts, completes after the app quits.
- **Rebuild state survives a crash:** a rebuild records its state in a small file under `~/.hearth`, not only in memory, so after a crash or a forced quit the next launch reports it as interrupted rather than forgetting it.
- **Backend crash:** the window shows that the backend stopped, an interrupted rebuild is reported from that file, and tasks continue in their own processes.

### Proof before the app is used daily

These are required before daily use, not results:

- Tests show:
  - the handshake refuses a server that answers HTTP but cannot derive the challenge's answer;
  - after the backend exits and another server binds its old port, the app sends that server no credentials and does not trust it;
  - the secrets never appear in the shell's or backend's logs;
  - a stopped backend's secrets no longer work.
- Tests show that the header goes only to the backend's API routes, never on a redirect elsewhere, and that page script cannot read the token.
- Tests show that navigation, new windows, frames, and requests to other origins are refused, and that the hostile-content test passes inside the app.
- Tests cover reload, closing and reopening the window, a second launch, and a backend crash.
- Tests show that quitting during a rebuild exits only after cancellation, cleanup, and the lock release finish, and that a crash mid-rebuild is reported as interrupted on the next launch.
- A test resumes a task from the dashboard, by answering its question or approving its tests, quits the app, and shows that the remaining stages complete and appear correctly after reopening.
- Tests show that an update refuses while work is running, that every writer refuses while the maintenance lock is held, that an update refuses records it cannot read before changing anything, that a failed update restores its backup automatically, and that a later rollback keeps the current data and restores the snapshot only after confirmation.
- A real run opens an installed copy from Finder without the working checkout. It finds the person's `claude`, `codex`, and `tmux` without the login shell's `PATH`, and records total memory across the app, the backend, and its children: at idle, with live transcripts, and during one guarded local inference job.
- A real update and rollback run against copies of the person's data before the first real update.

## Consequences

Opening Hearth becomes a Dock click, and reloads no longer end the session in the app.
The token never reaches page script in the app, which is stronger than the browser path.
Hearth depends on a stable base Python on the Mac; if it changes, the app says so instead of failing silently, and a reinstall of the runtime fixes it.
The app is built and installed locally, without notarization or a developer certificate.
Apple Silicon still requires an ad-hoc signature, and Gatekeeper's quarantine checks apply to downloaded copies, not to one built on the Mac; both are unverified until the first build.
Host-run agent code remains ADR-0037's accepted limitation; the app neither contains it nor widens it.

## Alternatives considered

### Pass the token to the page through a preload bridge

Page script could read the token; a main-process hook keeps it out of the page and survives reloads just as well.

### Freeze Python and MLX with PyInstaller

Whether MLX's Metal libraries survive freezing is unverified, and a single-user install does not need a self-contained bundle.

### A fixed port with a readiness check

An occupied port or an unrelated service on it becomes a failure mode; port 0 with a private handshake has neither.

### Closing the window quits

This matches Windows, but a Mac app that keeps running avoids a cold start on every reopen.

### Make tasks children of the app

Quitting would then stop or orphan work unless every quit asked about tasks; tasks launched as their own processes still need the whole-loop test above before that claim holds.
