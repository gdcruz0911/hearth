---
id: ADR-0044
title: Session drafts and opening the work folder without a preview
status: accepted
date: 2026-10-17
supersedes: []
amends:
  - ADR-0041
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/web.py
  - src/hearth/web_assets/sessions.js
  - desktop/src/main.ts
related_decisions:
  - ADR-0037
  - ADR-0038
  - ADR-0041
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-next-plan.md
---

# ADR-0044: Session drafts and opening the work folder without a preview

## Context

ADR-0041 lets three direct-session actions skip the preview-then-apply step: creating a session, sending a message, and stopping a turn.
Every other dashboard action keeps ADR-0037's preview rule.
Slice 2 needs two more: drafts that survive quitting the app, and opening a session's work folder to inspect what an agent changed.
The shell's browser storage is in memory, so a draft kept only in the page is lost when Hearth quits.
The keeper approved both actions without a preview on 2026-10-17, to be recorded as a narrow amendment.

## Decision

This amends ADR-0041's "Ordinary interaction and consequential actions" in one point: the list of person-directed session actions that need no preview gains two entries.

- **Saving a session's draft.** The keeper's unsent text for one session is stored in that session's task folder, with a version that only grows. A turn that starts empties the draft at the version it was sent from; a turn that cannot start keeps it. Saving starts no agent, sends nothing, and changes no run. A delayed save never brings back text that was already sent or overwrites newer text. Quitting the app waits for pending saves before the backend stops. If a save fails, or the page has not confirmed every draft within five seconds, Hearth asks whether to keep it open or quit without saving, and keeps it open by default; it never quits past an unsaved draft unasked.
- **Opening a session's work folder.** Hearth opens the worktree recorded for that session in Finder. The folder comes from the session record, never from the request, and must be the one Hearth made for the session. If Finder cannot open it, the keeper is told, with the folder's path.

Both use the existing authenticated session, API credentials, and server-origin check.
Every other point of ADR-0041 and ADR-0037 stays in force, including the preview rule for delegated-task actions.

## Alternatives considered

### Preview each save and each open

A preview for typing text or opening Finder adds a dialog that shows nothing the keeper does not already see, and a draft that needs confirming before it is kept would still be lost on quit.

### Keep drafts only in the page

This needs no decision but loses drafts on every quit, which the slice 2 proof forbids.

## Consequences

Drafts survive quitting and reopening. A draft file in the task folder is readable by code an agent runs as the keeper's user, like the messages it will receive anyway.
Opening Finder is a local side effect with no agent involvement.
