---
id: ADR-0051
title: Hide the task pipeline from the app
status: proposed
date: 2026-11-06
supersedes: []
amends:
  - ADR-0041
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/web_assets/dashboard.html
  - src/hearth/web_assets/dashboard.js
  - src/hearth/web_assets/shell.js
  - docs/commands.md
  - desktop/test/tasks-hidden.test.ts
  - tests/test_web.py
related_decisions:
  - ADR-0041
  - ADR-0049
related_commits: []
related_issues: []
related_design_notes: []
---

# ADR-0051: Hide the task pipeline from the app

## Context

On 2026-10-29 the keeper settled Hearth's direction: one window for working with the Claude and Codex CLIs, not an orchestrator. Decision 6 of that day hides and freezes the task pipeline. The keeper found tasks too manual and mostly chats in conversations. The `hearth task` CLI keeps working, and the keeper revisits the pipeline around 2026-12-29 and deletes it if unused.

The sidebar still had a Tasks entry, Open on still offered Tasks, and the app reopened on Tasks if that was the last view used. Hiding must not lose anything: the Inbox, Activity, Find, and the Hub already list tasks and link to their addresses.

The keeper's records on 2026-11-06 hold 40 tasks read for this decision: 35 done and 5 stopped (3 failed, 1 cancelled, 1 interrupted). All 5 stopped tasks stay in the Inbox for good, because the Inbox counts any recorded failure. A link shown whenever a task is in the Inbox would therefore never go away. None of the 40 has an open question or is at work, so under this decision the link is hidden on those records today.

## Decision

This amends ADR-0041 only in which views the sidebar offers. Under it:

- The sidebar's Tasks link is hidden unless a task is active. A task is active when it is running or queued, or waits on the keeper: an open question, tests to approve, outbound material to review, an open interactive session, or a plain wait. A stopped task with an open question counts; a stopped task without one does not.
- Stopped tasks stay in the Inbox and in Find, and finished tasks stay in Find.
- Open on no longer offers Tasks. With no address, the app opens on the chosen view or the last view, and a saved choice of Tasks in either setting is skipped, ending at Conversations.
- Every `#/tasks` address keeps working, including answering a question and the other task actions on the task's page.
- The task page's empty text no longer tells the keeper to start a task.

Unchanged: the `hearth task` CLI, task records, the backend's task routes, all task code, the Inbox, Find, and the Hub's task nodes and filter.

## Consequences

- The app reads as a place for conversations, and a task still at work announces itself.
- The Hub still draws tasks, so the pipeline is not invisible; removing them from the graph is left to the 2026-12-29 review.
- Find's wording still mentions tasks, since it is how a finished task is reached.
- Standard UI-10 names Tasks in the sidebar. If this ADR is accepted, UI-10 should say Tasks appears only while a task is active. It has not been changed.

## Proof

`desktop/test/tasks-hidden.test.ts` runs the real backend in the app, and:

- with only done and failed tasks, the link is hidden and the app opens on Conversations, including after Tasks was saved in either setting;
- a direct task address opens and Find reaches a finished task, with the link still hidden;
- a task with an open question brings the link back and reaches the answer box through the link and through the Inbox;
- a running task, a queued task, and a task with tests to approve each bring the link back.

Answering from the app through to completion is proved by `desktop/test/resume.test.ts`, which is unchanged.
