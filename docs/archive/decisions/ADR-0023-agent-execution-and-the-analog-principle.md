---
id: ADR-0023
title: Agent execution and the Analog principle
status: accepted
date: 2026-09-26
supersedes: null
superseded_by: null
amended_by:
  - ADR-0034
affected_components:
  - CONTEXT.md
  - src/hearth/workbench/
  - Hearth launchd routines
  - docs/workbench-plan.md
related_decisions:
  - ADR-0012
  - ADR-0013
  - ADR-0016
  - ADR-0018
  - ADR-0022
  - ADR-0024
  - ADR-0025
  - ADR-0026
related_commits: []
related_issues: []
related_design_notes:
  - CONTEXT.md
  - docs/workbench-spec.md
---

# ADR-0023: Agent execution and the Analog principle

## Context

Every Hearth decision so far follows the Analog principle in `CONTEXT.md`: Hearth never acts without the person, every change to a file, record, or derived index is previewed and then separately applied, and there is no watcher, background repair, automatic reindex, or daemon.
The principle lives in the glossary rather than an ADR, and ADR-0013, ADR-0016, and ADR-0018 cite it as the reason Hearth reports problems instead of repairing them.

The workbench delegates work.
An agent edits code, runs checks, and hands its result to a verifier and a reviewer while the person is elsewhere or asleep.
Under the principle as written, every run would need its own preview and approval, which rules delegation out.

On 2026-09-26 the person agreed that agents may run unattended inside their own worktree or container, that agents should be able to communicate with each other, and that Hearth may push task branches and open draft pull requests.
The aim is to change what needs approval in the moment while keeping the person in control of everything they own.

## Decision

The Analog entry in `CONTEXT.md` is replaced with:

> **Analog**:
> Hearth never changes what you own without you: your sources, your base branches, your memory, or your settings.
> Agents may work unattended, but only inside their own checkout or container, within limits you set in advance.
> What they produce waits for you to review, merge, or promote.
> Scheduled routines start, do bounded work, and exit; there is no always-on process.
> When something goes wrong or needs a decision, Hearth records it, tells you, and waits.
> _Avoid_: Autonomous, smart, seamless, background sync.

The person grants these standing permissions in advance, through the runtime profile, a task command, or an installed routine.
Each may then happen without approval in the moment:

| Action | Only when |
| --- | --- |
| An agent run edits files and runs commands | Inside its task worktree with limited permissions, or inside its container with any command, within its timeout and round limit, the headroom gate, and ADR-0025's concurrency limits |
| Hearth commits a checkpoint | On the task's own `hearth/*` branch |
| Hearth routes a board message | To another role, to local knowledge search, or to the person |
| Hearth pushes and opens or updates a draft pull request | For a project with `pr` enabled, on a `hearth/*` branch, after every gate passes |
| A routine runs | It is a launchd job the person installed: queue drain, vault refresh under ADR-0026, CI watching, notifications, inbox polling, or the morning brief |

Hearth itself, the orchestrator, only coordinates and records: it writes task records and receipts under `~/.hearth/`, sets up worktrees, and commits checkpoints on the task's own `hearth/*` branch.
It never edits a project's source or its main checkout, never merges, and never deletes work: evidence, outboxes, and anything a crashed run left behind move into the task's receipts.
A test fails if a full task and loop change the main checkout, and another fails if workbench code names a merge command.

These always need the person:

- Merging into any base branch. Hearth never enables auto-merge on a pull request it opened; the person may use auto-merge on their own pull requests.
- Promoting agent output into the vault, accepting a retro proposal, and approving tests when `--approve-tests` is set.
- Discarding a task's worktree and branch, and removing a record outside ADR-0026's vault rule; discarding refuses while the worktree has uncommitted changes, unless the person passes `--discard-uncommitted`.
- Changing the profile, including projects, providers, recall roots, routines, and limits.
- Answering a question an agent addressed to the person.

These never happen, whatever is approved:

- An agent writing to the vault, the knowledge database, the main checkout, or another project.
- An agent holding GitHub or SSH credentials.
- A permission-bypass flag outside the worker container.
- An automatic retry of a run that failed or was interrupted.
- A report that hides a failure: every run ends with what it did and did not check, and a status needs evidence (CODE-7).
- An agent starting another task or agent run. Hearth sets `HEARTH_TASK` in every agent's environment, and `hearth task new` refuses while it is set; on 2026-09-27 an interactive session that had received no prompt started a nested headless run on the person's quota.

Agents communicate only through the task board.
An agent writes messages to its outbox during a run, and Hearth routes them between runs, allows one answer per question, and records every message.

Hearth Knowledge's own operations keep ADR-0012 to ADR-0016's preview-then-apply pattern, diagnostic health, and ADR-0018's reported migrations.
The vault refresh in ADR-0026 is the only exception.

## Consequences

Delegation becomes possible: a brief queued at night can be a verified, reviewed draft pull request by morning.
The person's role shifts from approving each action to setting limits in advance, answering questions, and reviewing results, which changes Hearth's interaction model.
More happens while the person is not watching, so the task record, receipts, and notifications become how the person learns what happened.
A misbehaving agent is bounded by its checkout or container, its time and round limits, and the rule that nothing reaches a base branch, the vault, or the settings without the person.
The knowledge track's out-of-scope list in `docs/workbench-plan.md` keeps background repair out except for ADR-0026's vault refresh.
The workbench glossary terms in the specification are added to `CONTEXT.md` with this principle.

## Alternatives considered

### Keep the principle unchanged

Every run would be previewed and approved, so no work could happen unattended.
The workbench would shrink to an interactive session manager, which Claude Code's `--worktree` and `--tmux` flags already provide.

### Full autonomy, including auto-merge

Work would finish without the person, but a gap in checks or review would become a merged defect with no human judgment in between.

### Approving each run from the phone

Per-action approval is kept, but the person becomes the bottleneck and queued work stalls overnight.

### Direct conversation between agents

Headless command-line tools cannot receive messages during a run.
Unrefereed exchanges between models tend to agree, loop, and spend usage limits without a record or a bound.

### An always-on daemon

A resident process can react to events immediately, but it is exactly what the principle excluded.
launchd routines provide scheduling without one.
