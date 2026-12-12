---
id: ADR-0034
title: Supervisor dispatch through the operator interface
status: accepted
date: 2026-09-30
supersedes: []
amends:
  - ADR-0023
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/
related_decisions:
  - ADR-0023
  - ADR-0031
  - ADR-0032
  - ADR-0033
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0034: Supervisor dispatch through the operator interface

## Context

ADR-0023 lists "an agent starting another task or agent run" among the actions that never happen.
It was written after 2026-09-27, when an interactive session that had received no prompt started a nested headless run on the person's quota.
ADR-0033 defines a supervisor that starts, loops, and cancels tasks for the person, which that rule forbids.

## Decision

This amends ADR-0023 under ADR-0031, which must be accepted first, and takes effect only together with ADR-0033, which also requires ADR-0029 and ADR-0032.
Accepting it approves the design; no supervisor gains dispatch authority until ADR-0033's tool-restriction and launch-channel tests pass for its provider.
It changes only these points of ADR-0023:

1. The never-action "An agent starting another task or agent run" becomes: "A worker, meaning any agent run Hearth starts for a task, starting another task or agent run, or any agent starting one other than a supervisor through the operator channel of ADR-0033."
   Workers remain forbidden from dispatching.
   Hearth keeps setting `HEARTH_TASK` in every worker's environment, and every command that starts work keeps refusing while it is set; this guard blocks ordinary nested calls, but a worker with shell access could unset it, so it is not a boundary.
   A stronger boundary for workers waits for isolated execution, which is deferred with the worker container.
2. The standing-permission table gains one row: "The supervisor starts a task, runs a task's loop, or cancels a task, only when the person started that supervisor session, only through the operator channel of ADR-0033, and only within the person's request; cancelling only when the person asks."
3. A loop the supervisor runs publishes under the same row of ADR-0023 as a loop the person runs: a draft pull request for a project with `pr` enabled, after every gate passes; approval of outbound material from a task that received recalled evidence stays with the person under ADR-0032.

Every other point of ADR-0023 stays in force, including the actions that always need the person, the headroom gate, the concurrency limits, and the prohibition on permission-bypass flags outside the worker container.

## Consequences

The person can have one agent dispatch and follow work, while workers remain forbidden from starting anything.
Dispatch authority exists only through ADR-0033's operator channel; a session without it, or a provider whose tool restriction and channel have not passed their tests, has none.
Workers are held to the prohibition by a guard, not a boundary, until isolated execution exists.
A supervisor could still start a task the person did not intend within its request, bounded by the slots, the headroom gate, and every task being visible and cancellable.

## Alternatives considered

### Let any interactive session the person opened dispatch

That is the situation of 2026-09-27: nothing would distinguish a session the person directed from one acting on its own.

### Keep the prohibition and have the person start every task

This keeps the rule simple but removes the single-conversation interaction the person wants for v1.
