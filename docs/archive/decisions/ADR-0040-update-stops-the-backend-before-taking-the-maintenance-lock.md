---
id: ADR-0040
title: An update stops the backend before it takes the maintenance lock
status: accepted
date: 2026-10-09
supersedes: []
amends:
  - ADR-0038
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/maintenance.py
  - src/hearth/install.py
  - src/hearth/cli.py
  - src/hearth/workbench/tasks.py
  - desktop/src/main.ts
  - docs/workbench-plan.md
related_decisions:
  - ADR-0037
  - ADR-0038
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0040: An update stops the backend before it takes the maintenance lock

## Context

ADR-0038 orders an update so that it takes an exclusive maintenance lock under `~/.hearth` and then stops the backend.
D1 built that lock as an `flock` on `maintenance.lock`: every Hearth command that writes holds it shared for its whole run, and `hearth web`, which opens the database, holds it shared for as long as it runs.
An exclusive lock cannot be taken while any shared holder remains, so the updater cannot take the lock while the backend it means to stop is running.
HANDOFF recorded this on 2026-10-08 as a difference for D4 to resolve, not a decision.

Stopping the backend first opens a gap before the lock is held.
A loop the dashboard resumed, after the person answered a question or approved tests, runs as its own `hearth` process and takes its own shared lock only when it starts (ADR-0037, ADR-0038).
If the updater took the lock in that gap, the loop would start, find the lock held, and refuse, leaving an answered task that never continues.
A terminal command, or a task started from a terminal, can begin in the same gap.

ADR-0038 also says the update switches to the new runtime only after the new backend starts, while the lock still holds everything still; the new backend is itself a writer, so it would refuse under the updater's own lock.

On 2026-10-09 the person chose to stop the backend first and recheck once the lock is held, over giving the backend an action that releases its lock without exiting.

## Decision

This amends ADR-0038's update procedure, under ADR-0031.
Everything else in ADR-0038's update section stands: refusing while work runs, the backup, the record checks before live data is touched, installing beside the old runtime, the automatic restore before the lock is released, and the confirmed rollback after it.

### Order

1. **Refuse early.** Before anything stops, the update refuses, and names what is running, if any task is running, queued, or waiting, if a live process recorded in a task's `resume.json` is still running, or if a dashboard rebuild holds `rebuild.lock`.
2. **Stop the backend.** The app stops its backend the way it does on quit, which waits for a rebuild's cancellation and cleanup; because of step 1 there should be none.
3. **Take the lock.** The updater takes the maintenance lock exclusively without waiting. If any writer holds it, the update stops, starts nothing new, tells the person which command to finish or close, and the app starts the old backend again.
4. **Recheck under the lock.** With the lock held, the updater repeats every check from step 1. Anything that started in the gap between steps 2 and 3, such as a resumed loop or a task started from a terminal, is found here; the update then releases the lock, changes nothing, and the app starts the old backend again.
5. **Update under the lock.** Backup, record checks, migration, and switching run as ADR-0038 orders them, while the lock holds every writer off.
6. **Release, then start.** The updater releases the lock, and only then does the app start the new backend, as an ordinary writer.

### A resumed task never needs the person's action again

When the person answers a question or approves tests from the dashboard, the answer or approval is recorded first, and `resume.json` then names the command that continues the task, `loop` or `approve-tests --resume`.
By the time that command runs, the question may already be answered and the approval already recorded, so asking the person to answer or approve again would not work.
A resumed command that refuses because an update holds the lock therefore:

- leaves its recorded action as it is and keeps `resume.json`, marked as refused by an update rather than finished;
- is continued after the update without repeating the action: once the new backend has started, the updater runs each such task's recorded command again, through the same detached path the dashboard uses;
- can also be continued by hand with `hearth task resume <id>`, which runs the recorded command and nothing else, and refuses when there is no refused resume to continue.

The person is told which tasks were continued, and which, if any, still need `hearth task resume`.
D4 tests this for an answer and for an approval: the command refuses under the lock, nothing about the person's action changes, and the task completes after the update without the action being repeated.

### Work inside the update

Work that must run during the update with the new runtime, such as checking that it reads every record format, running a migration, or starting the new backend to prove its handshake before switching, runs as the updater's own child, under one contract:

- **Handing over.** The updater passes its locked descriptor only to these children, named by an explicit argument such as `--maintenance-fd`, and to no other process.
- **Validating.** Before doing anything, the child checks that the descriptor is a regular file with the same device and inode as `<HEARTH_HOME>/maintenance.lock`, that the file is held exclusively (opening it again and asking for a shared lock without waiting must fail), and that the supplied descriptor itself owns that lock: asking for the same exclusive lock on it without waiting must succeed. Another holder makes that request fail, so an unlocked descriptor for the same file, passed while the update holds the lock, is refused; on the owner the request changes nothing. If any check fails, the child refuses and changes nothing.
- **Never weakening the lock.** An `flock` belongs to the open file description, not the process, so a child that unlocked the descriptor or asked for a shared lock on it would release or downgrade the updater's lock as well; this was confirmed on this Mac on 2026-10-09. The ownership request above is the only `flock` call the child makes on it: it asks for the exclusive lock the descriptor already holds, never unlocks it, and never asks for a shared one. On this Mac on 2026-10-10, 20,000 such requests from a child, against four processes competing for the lock throughout, never let any of them take it. After validating, the child marks the descriptor close-on-exec, so nothing the child starts, agents included, receives it.
- **Ending before release.** A trial backend started to prove its handshake is stopped and reaped before the updater releases the lock, and the updater releases it only after every child it handed the descriptor to has exited. Only then does the app start the new backend as an ordinary writer.

## Consequences

The update order becomes possible with the lock D1 built, without new machinery in the backend.
A short gap exists between stopping the backend and taking the lock; the recheck in step 4 makes anything that slips into it stop the update instead of being broken by it.
A resumed loop can still refuse if it starts during the update itself; its recorded action is kept, and the updater, or `hearth task resume`, continues it afterwards without the person repeating it.
The lock is `<HEARTH_HOME>/maintenance.lock`, so it guards every Hearth command that runs with the same `HEARTH_HOME`, including ones given an explicit `--profile` or `--database`.
It does not guard a command run with a different `HEARTH_HOME`, which takes a different lock even when it opens the same database; this was confirmed with scratch runs on 2026-10-09.
Trial runs with their own `HEARTH_HOME` must therefore use their own data, as the desktop tests and the installer's check already do, and an update cannot detect one that does not.
D4 tests each step: a writer holding the lock at step 3, a resumed loop and a terminal task starting in the gap, the resumed answer and approval continuing after the update, a child refusing a descriptor that is not the maintenance lock or does not itself own it, the descriptor never reaching a grandchild, and the trial backend reaped before release.

## Alternatives considered

### The backend releases its lock for the update and keeps running

ADR-0038's order would then hold as written, but the backend would need a new action, a state in which it runs without the lock and must refuse to write, and tests that no request writes in that state; stopping it is simpler and is what quitting already does.

### Wait for the lock instead of failing

A blocking wait would hang the update behind any long command, such as an import, with nothing telling the person why.

### Start the new backend under the updater's lock as an exception to the writer rule

A backend that skips the lock when told to would be a standing way around it; inheriting the updater's own descriptor gives the same result without any process holding the lock it did not take.
