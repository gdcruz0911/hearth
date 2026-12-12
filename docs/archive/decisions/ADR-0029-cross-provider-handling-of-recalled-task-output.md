---
id: ADR-0029
title: Cross-provider handling of recalled task output
status: accepted
date: 2026-09-29
supersedes: []
superseded_by: null
affected_components:
  - src/hearth/workbench/recall.py
  - src/hearth/workbench/tasks.py
related_decisions:
  - ADR-0023
  - ADR-0024
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-spec.md
---

# ADR-0029: Cross-provider handling of recalled task output

## Context

ADR-0024 limits which note excerpts each provider may receive, through each provider's recall roots.
An agent can quote or paraphrase an excerpt in its code, findings, messages, or reports.
A later provider in the same task may receive that output even though Hearth never sends it the excerpt directly.

## Decision

This extends ADR-0024; it supersedes nothing.

Whenever Hearth sends recalled evidence to an agent in a task, in a brief or as an answer to the agent's question, it records the folders that agent was permitted to receive excerpts from.
It records that whole permitted scope, not only the folders the delivered excerpts came from.
From then on, Hearth treats all agent-written output in that task as potentially carrying evidence from every recorded folder.

A provider may take part in the task only if its current recall scope for that project covers every recorded folder, meaning each recorded folder lies inside one of the folders that provider may receive excerpts from.
Hearth checks this before every later agent run in the task, whatever that run's prompt contains, including implementation, tests-first test writing, verification, review, fixes, CI fixes, and retrospectives.
The agent that first received the evidence gets no exemption if its permission has since been revoked.
If a record lacks the information needed to establish coverage, the provider is refused.
A refused step does not run, and Hearth reports why; if no permitted provider can perform a role the task needs, the task stops there.

Matching or removing quoted text does not replace this permission check, because an agent can paraphrase an excerpt.
This decision grants no new provider access and no new recall folders.
ADR-0024 continues to govern GitHub and every other destination.

## Consequences

A provider with no recall permission, currently Antigravity, cannot take part in any task that received recalled evidence.
Because review needs another model family, a recall task implemented by Claude stops when Codex is the only other reviewer and is unavailable.
A task may stop after permissions change, and a broadly scoped recording can keep a provider with narrower access from joining later.
The person can change permissions and resume the task.
This check governs what Hearth sends between providers within a task.
It does not confine an agent's own file tools to its recall folders, and it does not govern the person's own interactive sessions with the command-line tools.

## Alternatives considered

### Scan agent output for copied excerpts before each transfer

An exact-match scan misses a paraphrase, so it would give a false sense of containment.

### Let each provider keep receiving its own earlier output

A provider whose permission was revoked would still receive material recalled under its old permission.

### Record only the folders that supplied excerpts

Recording the union of the folders the delivered excerpts actually came from would be just as safe for what Hearth delivered, because those excerpts came only from those folders, and it needs no attribution of agent output to folders.
It would let providers with narrower access join more tasks.
Hearth records the broader permitted scope instead because that scope is already computed when excerpts are chosen, which keeps the check simple, at the cost of refusing more providers than necessary.
