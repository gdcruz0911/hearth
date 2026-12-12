---
id: ADR-0042
title: Keeper settings and scoped handoff
status: proposed
date: 2026-10-13
supersedes: []
amends:
  - ADR-0029
  - ADR-0033
  - ADR-0037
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
  - ADR-0031
  - ADR-0032
  - ADR-0041
  - ADR-0043
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-ui.md
  - docs/workbench-next-plan.md
---

# ADR-0042: Keeper settings and scoped handoff

## Context

This proposal was separated from ADR-0041 on 2026-10-13 so direct sessions can be decided without approving later settings and context-transfer authority.
It belongs to slice 3 of [the implementation plan](../workbench-next-plan.md).
It remains proposed and changes no accepted permission.

## Decision

If accepted, this amends only the named points of ADR-0029, ADR-0033, ADR-0037, and ADR-0039 under ADR-0031.
It builds on the direct-session design in ADR-0041, which must be accepted before these session interactions ship.

### Keeper-owned settings

ADR-0039's by-hand-only roles rule becomes a choice of editing by hand or through a validated keeper-owned settings action.
The UI previews the exact role changes and uses an authenticated, state-bound apply with atomic replacement and refusal on conflicting edits.
Workers and supervisors retain no setting-write operation.
Resolved roles still belong to the task snapshot; changing defaults affects new tasks, never an existing task's later runs.
Per-session next-turn overrides are recorded separately from global or project defaults.
This also amends ADR-0037's terminal-only settings rule and ADR-0033's terminal-only reserved operations for the keeper's role settings alone.

### Scoped handoff

ADR-0029's recorded-scope coverage rule also applies to Hearth-mediated transfers between direct sessions and tasks.
Destination permission is checked before each delivery against all inherited scopes, not only the visible excerpt.
Unknown provenance is refused, and selecting, paraphrasing, or summarizing material does not remove its scope.
Destination records retain those restrictions for subsequent runs and publishing.
Existing prohibitions on GitHub disclosure and ADR-0032's exact-copy refusal and human review remain unchanged.

Supervisor evidence access is outside this decision and remains proposed separately in [ADR-0043](ADR-0043-scoped-supervisor-evidence.md).

## Alternatives considered

By-hand configuration alone keeps everyday model defaults out of the app.
Copying selected output without inherited scope would lose the restrictions on paraphrased private evidence.
Approving this alongside direct sessions would grant later authority before it is needed.

## Consequences and proof

The keeper can change role defaults and deliberately share results between permitted sessions.
Before enabling settings, test invalid configuration, conflicting edits, atomic replacement, unauthorized writes, and preservation of existing task role snapshots.
Before enabling handoff, test destination preview, exact delivery receipts, missing provenance, revoked permissions, scope inheritance, and publication restrictions.
Selection of a smaller excerpt must not bypass the source's recorded scope.
Acceptance approves the design; these operations stay unavailable until their required checks pass.
