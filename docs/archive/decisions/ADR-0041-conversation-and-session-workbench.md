---
id: ADR-0041
title: Conversation and session workbench
status: accepted
date: 2026-10-12
supersedes: []
amends:
  - ADR-0022
  - ADR-0025
  - ADR-0037
  - ADR-0038
superseded_by: null
amended_by:
  - ADR-0044
  - ADR-0045
affected_components:
  - PRODUCT.md
  - VISION.md
  - CONTEXT.md
  - docs/standards/design.md
  - docs/workbench-ui.md
  - docs/workbench-next-plan.md
  - src/hearth/workbench/
  - src/hearth/web.py
  - src/hearth/web_assets/
  - desktop/src/
related_decisions:
  - ADR-0033
  - ADR-0039
  - ADR-0042
  - ADR-0043
  - ADR-0023
  - ADR-0024
  - ADR-0031
  - ADR-0032
  - ADR-0034
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-ui.md
  - docs/workbench-next-plan.md
---

# ADR-0041: Conversation and session workbench

## Context

The keeper wants a personal agentic organ and a usable workbench with multiple CLIs and models.
On 2026-10-12 the keeper asked to make this direction explicit and chose direct agent sessions first, then delegation and memory.
The current desktop shell mostly displays tasks started elsewhere.
Provider launch rows and role files exist, but do not supply a session composer, model picker, or complete interaction from request to result.
The accepted supervisor is restricted to status summaries, and the roles file can be edited only by hand.
Direct sessions need specific changes before the proposed UI can be implemented honestly.
The settings and supervisor restrictions remain outside this record after the scope split on 2026-10-13.

This record proposes mechanisms that follow the approved product priority.
The keeper has not yet explicitly accepted this narrowed decision.
It covers the first three Decision sections needed by slices 1 and 2; the later authority changes were moved into ADR-0042 and ADR-0043.
The keeper accepted it on 2026-10-13.

## Decision

If accepted, this amends only the points below under ADR-0031.
All other points of the named records remain in force.
The workflow and proof are specified in [workbench-ui.md](../workbench-ui.md) and [workbench-next-plan.md](../workbench-next-plan.md).

### Direct sessions and UI hierarchy

The primary work area contains a persistent conversation, a visible CLI/model/effort choice, a composer, agent activity, and linked results.
The keeper can open multiple direct sessions, with separate writable task worktrees for coding work, before using a supervisor.
A read-only exchange does not automatically enter the full task checking loop.
The first direct sessions are project-bound and use the existing project provider policy.
Personal conversations without repositories need a later decision defining their tools, output location, and allowed disclosure; this record grants none of that access.

This replaces UI-6's Hub-first hierarchy with the conversation work area as the first-launch destination and restoration of the last view on subsequent launches.
The Hub and Knowledge remain accessible secondary views.
Existing visual tokens, status semantics, accessibility requirements, and local-only interface assets remain.

ADR-0022's permitted generated workbench artifacts expand to include conversation messages and session replies, always labeled as agent output.
Hearth Knowledge's evidence-only answering and code boundary are unchanged.

### Runtime records and capabilities

ADR-0025 continues to require official, unmodified CLIs and their own sign-in flows.
Its four-field normalized result is extended only as needed for visible session activity, reported model, and instruction delivery, retaining the raw events and identifying unsupported fields.
The exact event and record schema must be defined and versioned in slice 1; no unverified provider capability is inferred from the schema.
Argument tables remain the execution mechanism; this amendment requires no provider class framework.

Direct session turns count toward the same concurrency and headroom rules as delegated runs.
The keeper can change model or effort for a future turn when supported; a running turn keeps its original choice.
Changing provider or CLI creates a new session with a fresh keeper-entered request, not an invented migration of internal session state.
Transfer of existing session context awaits ADR-0042; this record does not enable it.
The invocation must establish actual resume and tool behavior through real-run checks before offering it in the UI.
This record does not widen worker tools, recall roots, or access to personal connectors.

### Ordinary interaction and consequential actions

ADR-0037 and ADR-0038 gain direct-session creation, sending a message, and stopping that session's active turn as person-directed UI actions.
They require the existing authenticated session, API credentials, and server-origin check, plus durable IDs for retry-safe sends and stops.
An ordinary send is the keeper's explicit direction to the visible destination within its established context and permissions; it needs no additional preview-then-apply step.
A stop also needs no additional preview and retains partial work and receipts.
The current preview rules remain for delegated-task actions.
Role settings, publishing, discard, and promotion retain their existing terminal-only rules.
Existing attachment and recall rules still govern additional context; cross-session transfers await ADR-0042.
Starting a conversation alone performs no model work.

Under ADR-0038, quitting Hearth stops an active direct turn cleanly and preserves the conversation and work for explicit continuation.
Closing the window while Hearth remains in the Dock does not stop it.
Delegated tasks retain their detached-process lifecycle and can continue after the app quits.
The interface states this distinction before delegation, and recovery neither resends messages nor automatically retries interrupted turns.
Implementation must test shutdown, process cleanup, partial-output retention, and recovery before enabling direct runs.

## Deferred decisions

Keeper-owned role settings and cross-session handoff belong to slice 3 and remain proposed in [ADR-0042](ADR-0042-keeper-settings-and-scoped-handoff.md).
Supervisor access to selected findings, reports, diffs, or transcripts belongs to slice 4 and remains proposed in [ADR-0043](ADR-0043-scoped-supervisor-evidence.md).
Accepting this record does not accept either later proposal or change the supervisor's status-only allowlist.

## Alternatives considered

A supervisor-only front door leaves direct access to multiple agents unresolved and makes every exchange depend on delegation.
Adding more dashboard widgets improves monitoring without completing the session workflow.
Rebuilding the backend would replace useful execution and knowledge foundations before proving a need.
Requiring a preview for every ordinary message adds friction without clarifying the visible destination and scope.
A single record combining all milestones would approve later authority before it is needed or implemented.

## Consequences and proof

The keeper can start, steer, inspect, compare, and return to direct agent work in one app.
Conversation records, retry-safe sends, direct-turn cleanup, and truthful model reporting become required backend behavior.
Tests cover duplicate send, failed resume, stop races, separate worktrees, queued instructions, accurate model identity, and restart recovery.
Real provider runs establish the offered tool and session capabilities, including resumed turns and cancellation of the actual child process tree.
The installed-app proof includes a real streamed conversation with its transcript visible from the start, alongside recorded memory sampling for the remaining D5 measurement.
The unexplained embedding-model load must be understood and addressed before the two-agent slice runs.
Accepting this design does not claim these checks passed or the capabilities shipped.
