---
id: ADR-0050
title: Usage never blocks a conversation
status: proposed
date: 2026-11-06
supersedes: []
amends:
  - ADR-0041
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/web_assets/sessions.js
  - src/hearth/web_assets/dashboard.html
  - src/hearth/web_assets/dashboard.css
  - src/hearth/web_assets/dashboard.js
  - tests/test_sessions.py
  - desktop/test/sessions.test.ts
related_decisions:
  - ADR-0041
  - ADR-0042
  - ADR-0049
related_commits: []
related_issues: []
related_design_notes: []
---

# ADR-0050: Usage never blocks a conversation

## Context

ADR-0041 says direct session turns count toward the same concurrency and headroom rules as delegated runs.
So `sessions.send` refused a turn with a 409 when the conversation's agent had used 90% or more of its five-hour or weekly plan limit.
On 2026-10-29 the keeper settled Hearth's direction: one window for working with the Claude and Codex CLIs, not an orchestrator.
Decision 9 of that agreement says usage is always visible and never blocks a conversation, with an optional warning at a level the keeper sets, default 90%, while the task pipeline keeps its 90% block.
A conversation is the keeper typing to their own agent, so the CLI's own limit is the only limit that should stop it.

## Decision

This amends one sentence of ADR-0041: direct session turns still count toward the concurrency rules, and no longer toward the headroom rule.

### A conversation sends at any usage

`sessions.send` no longer reads usage.
Tasks keep their block in `tasks.py`, including `--force`, unchanged.

### Usage is shown in the conversation view

`sessions.listing` adds the rows of `usage.report` under `usage`, and the conversation view shows a small bar and number for each agent's five-hour and weekly windows under the composer.
A number the logs do not report reads "not reported" with no bar (UI-8), never 0%.
A window whose reset has passed is not reported either, because `usage.report` already drops it.
A log that cannot be read leaves every number not reported, and the conversation list still loads.

### The warning only warns

When the conversation's own agent reaches the level on either window, a line under the composer says so and that window's bar changes color; the send button stays as it was.
It uses the `--attention` color (UI-2 has no warning color), and it is its own live region, announced only when its text changes.
Nothing about the send button or the send request depends on it.
The level is a select in the Details tab, "Warn when usage reaches": Off, 50, 70, 80, 90, 95, or 100%, default 90.

### The level is kept the way "Open on" is kept

The level is stored in `localStorage` under `hearth-usage-warn`, as `hearth-default-view` is.
No settings file or write route is added, because ADR-0042's keeper-owned settings are still proposed.

## Consequences

- A conversation can reach an agent's own plan limit, and then the CLI's own refusal is what the keeper sees.
- Each list refresh, every 4 seconds or faster while a reply runs, now reads the usage logs; the Codex read took 14 ms on this Mac on 2026-11-06, and it reads more as `~/.codex/sessions` grows.
- The conversation view depends on the `provider`, `five_hour`, and `week` keys of `usage.report`; if they are renamed, it reads "not reported" rather than failing.
- The desktop app gives each backend a new in-memory storage partition (`desktop/src/main.ts`), so a chosen level returns to 90% on every launch, as "Open on" returns to "Last view".
  The default still warns, so this loses a preference and never a warning.
- A task reading an unreadable usage log still fails with an error, as it did before; only the conversation path handles it.

## Verification

- Python tests, with real usage files: a conversation sends at 100% while `task new` is refused, usage without a sample is listed as missing and not as zero, and an unreadable log stops neither the list nor a send.
  The 100% test failed with the 409 before the refusal was removed.
- Desktop tests in the real app with a fake Claude: the warning appears at the set level, names only the window that reaches it, clears on Off, and a send still launches the agent at 100%; unreported usage reads "not reported" and warns about nothing.

## Open questions

- Should the level survive a restart?
  That takes a persistent store, which would also fix "Open on", and it belongs with ADR-0042's settings or with the reasons the storage partition is in-memory.

## Alternatives considered

- **Keep the block and add an override button.** Rejected: decision 9 says never blocks, and a click per message is still a block.
- **A file-backed level in Hearth's home.** Deferred: it survives a restart, but it adds a settings store ahead of ADR-0042.
- **Warn about both agents in every conversation.** Rejected: a conversation sends to one fixed agent, and the other's numbers are already on the usage line.
