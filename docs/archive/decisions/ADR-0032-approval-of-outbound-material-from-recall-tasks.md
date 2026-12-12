---
id: ADR-0032
title: Approval of outbound material from recall tasks
status: accepted
date: 2026-09-30
supersedes: []
amends: []
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/recall.py
  - src/hearth/workbench/tasks.py
related_decisions:
  - ADR-0023
  - ADR-0024
  - ADR-0029
related_commits: []
related_issues: []
related_design_notes:
  - docs/commands.md
---

# ADR-0032: Approval of outbound material from recall tasks

## Context

ADR-0024 says GitHub never receives vault excerpts, and Hearth publishes an approved task by pushing its branch and opening a pull request.
An agent that received recalled excerpts can copy or paraphrase them into code, commit messages, or its report, which becomes the pull request text.
ADR-0029 governs what Hearth sends between providers; it does not cover publication.
A check that looks for copied text cannot detect a paraphrase.

## Decision

This extends ADR-0024; it supersedes and amends nothing.

Before Hearth publishes a task in which any agent received recalled evidence, it checks everything it would send: the pull request title and body, every commit message, and every added line in the commits it would push.
If that material contains a run of words copied from a delivered excerpt, Hearth refuses to publish, names the document and chunk without quoting the excerpt, and no approval can override the refusal.
Otherwise, Hearth publishes only after the person has read the exact material and approved it.
Approval means the person reviewed the material and found it permissible under ADR-0024, which still forbids vault excerpts on GitHub; it does not authorize sending material ADR-0024 prohibits, which only a deliberate amendment of ADR-0024 could allow.
Hearth shows the material, saves it in the task before anything is sent, and gives it an approval code derived from the branch's head commit and the pull request's title and body, so any later change needs a new approval.
Only the person can approve; an agent running inside a task cannot.
Unattended publishing stops at this point for such a task, and the person approves later.
A task in which no agent received recalled evidence publishes as before.

## Consequences

A paraphrase the scan cannot detect is caught only if the person notices it while reviewing; the person's approval is a judgement that the material contains no vault excerpt, not a permission to publish one.
A task that edits Hearth's own documents may copy text that also exists as a snapshot in the notes folder and be refused; that text is vault material under ADR-0024, so the task is changed to remove it rather than published by hand.
Every recall task needs one more step from the person before its pull request exists.
Destinations other than GitHub need their own check before they are built.

## Alternatives considered

### Exact-match refusal alone

It would let every paraphrase through without anyone looking, which leaves ADR-0024's promise unenforced for the likeliest case.

### Approval alone, without the refusal

A copied excerpt is certain to be private material, so refusing it outright costs nothing and does not depend on the person noticing it.

### Never publish recall tasks

This is the safest option, but it throws away work whose outbound material the person has read and found safe.
