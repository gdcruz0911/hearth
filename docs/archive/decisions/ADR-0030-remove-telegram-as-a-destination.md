---
id: ADR-0030
title: Remove Telegram as a destination
status: accepted
date: 2026-09-29
supersedes: []
amends:
  - ADR-0022
  - ADR-0024
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/
  - docs/workbench-plan.md
  - docs/workbench-spec.md
related_decisions:
  - ADR-0022
  - ADR-0024
  - ADR-0031
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0030: Remove Telegram as a destination

## Context

ADR-0022 allows the workbench to make HTTPS requests to the Telegram Bot API, and ADR-0024 lists Telegram as a destination for task IDs, statuses, stop reasons, counts, and agent questions of up to 500 characters.
No Telegram code was ever written.
On 2026-09-29 the person removed Telegram notifications and phone replies from the plan.
A 500-character limit would not have stopped an agent question from quoting a note.

## Decision

This amends ADR-0022 and ADR-0024 under ADR-0031, which must be accepted first, and changes only these points:
ADR-0022's permission to make HTTPS requests to the Telegram Bot API, and ADR-0024's Telegram destination and its mentions of Telegram messages.
Every other point of both records stays in force.

The workbench does not send anything to Telegram and does not make requests to the Telegram Bot API.
Its only permitted HTTPS destination under ADR-0022 is TypeSafe for Jev, besides the command-line tools and GitHub that ADR-0024 lists.
ADR-0024's Telegram row, and its mentions of Telegram messages, no longer apply.
Results of unattended runs are read on the Mac, through `hearth task list` and the command center.

Bringing Telegram or another messaging service back requires a new ADR, which must also say how an outbound message is kept from carrying recalled note excerpts.

## Consequences

Hearth has one fewer outbound destination and no bot token to keep.
Unattended runs cannot notify the person or take answers from a phone; a waiting task waits until the person looks.
Standards that mention Telegram in passing, such as CLI-4, TEST-2, and CODE-5, remain correct and need no change.

## Alternatives considered

### Edit ADR-0024 and ADR-0022 directly

ADR-0031, like ADR-0001 before it, requires a new record for a changed decision, so the accepted records keep their original text.

### Supersede ADR-0022 and ADR-0024 in full

Restating two large accepted records to remove one destination would risk accidental changes and renumber every reference to them.

### Keep Telegram allowed but unbuilt

An allowed destination with no code is harmless today, but a later implementation could rely on the old permission without revisiting the excerpt risk.
