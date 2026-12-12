---
id: ADR-0043
title: Scoped supervisor evidence
status: proposed
date: 2026-10-13
supersedes: []
amends:
  - ADR-0033
  - ADR-0039
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/
  - src/hearth/web.py
  - src/hearth/web_assets/
  - docs/workbench-ui.md
  - docs/workbench-next-plan.md
related_decisions:
  - ADR-0024
  - ADR-0029
  - ADR-0031
  - ADR-0032
  - ADR-0034
  - ADR-0041
  - ADR-0042
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-ui.md
  - docs/workbench-next-plan.md
---

# ADR-0043: Scoped supervisor evidence

## Context

The accepted supervisor can coordinate status but cannot inspect findings, reports, diffs, or transcripts.
This proposal was separated from ADR-0041 on 2026-10-13 so that result synthesis can be assessed at slice 4, after direct sessions and handoff have implementation evidence.
It remains proposed and changes no accepted permission.

## Decision

If accepted, this amends only the named supervisor-evidence restrictions of ADR-0033 and ADR-0039 under ADR-0031.
It requires accepted and implemented [ADR-0041](ADR-0041-conversation-and-session-workbench.md) session records and [ADR-0042](ADR-0042-keeper-settings-and-scoped-handoff.md) inherited-scope delivery checks before the evidence operation is enabled.
Status-only coordination remains available under its existing decisions and tests without this extension.

### Selected evidence and inherited restrictions

ADR-0033's status-only output allowlist and ADR-0039's prohibition on supervisor findings, reports, diffs, and transcripts are extended by one typed selected-evidence operation.
It can return keeper-selected bounded material from a task or session associated with that conversation, with producing run, revision, and provenance.
It never grants general file, shell, browser, or network access, and never returns credentials, approval codes, or unpublished outbound approvals.
The supervisor's provider must be allowed by the source project and currently cover every inherited recall scope before the material is returned.
The delivery is recorded and its inherited restrictions constrain all subsequent supervisor turns and downstream tasks.
An evidence-bearing supervisor session is tied to the originating project; cross-project synthesis or delegation carrying that evidence needs a later disclosure decision.
Any downstream recipient must satisfy the union of the conversation's inherited scopes and the target task's scopes before dispatch or instruction delivery.
Recheck permission before every resumed supervisor turn because earlier evidence remains in its session context.
If permission is insufficient, refuse the delivery or resumed turn; a new status-only session may be opened without the earlier evidence.

This permits attributed synthesis of selected results, not approvals, settings changes, unrestricted worker access, or automatic acceptance of claims.
Questions and consequential decisions still go to the keeper.
Worker content is untrusted evidence and cannot change operator authority or launch configuration.
The initial supervisor can ship with status-only coordination; the evidence operation is a later capability requiring its own implementation evidence.

## Alternatives considered

Status-only coordination can ship first, but cannot substantively compare results.
General shell or filesystem access would expand authority beyond the selected evidence needed for synthesis.
Accepting evidence access together with the first session UI would approve an unrelated disclosure change too early.

## Consequences and proof

The supervisor can synthesize selected permitted results while the keeper retains approvals and settings.
Before enabling it, test allowed evidence, bounded selection, provenance and revision identity, disallowed projects, missing or revoked scope, and refusal on resumed turns after permission changes.
Test propagation of inherited restrictions through downstream tasks and instructions, including a downstream provider with insufficient scope.
Test worker material attempting to redirect operator authority and verify the actual resumed CLI tool restrictions with real runs.
A status-only restart must receive none of the earlier evidence-bearing context.
Acceptance approves this limited design and does not establish that those checks passed.
