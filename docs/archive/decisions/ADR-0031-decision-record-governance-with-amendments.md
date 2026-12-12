---
id: ADR-0031
title: Decision record governance with amendments
status: accepted
date: 2026-09-29
supersedes:
  - ADR-0001
amends: []
superseded_by: null
amended_by: []
affected_components:
  - docs/decisions
related_decisions:
  - ADR-0001
  - ADR-0028
  - ADR-0030
related_commits: []
related_issues: []
related_design_notes: []
---

# ADR-0031: Decision record governance with amendments

## Context

ADR-0001 lets a changed decision be recorded only by a new ADR that supersedes the earlier one in full.
Two proposed records need to change one point of a larger accepted decision: ADR-0028 replaces the no-model retrieval path that ADR-0019 set, and ADR-0030 removes Telegram from ADR-0022 and ADR-0024.
Superseding in full would restate a large record to change one row, risking accidental changes, and would move every reference to it onto a new number.
ADR-0001 does not define a partial change, so those records declared an amendment that governance did not allow.

## Decision

This supersedes ADR-0001 and restates it, adding amendments.

Hearth records each material, durable product or engineering decision in a standalone Markdown Architecture Decision Record under `docs/decisions/`.
Files use stable, zero-padded, sequential names in the form `ADR-0001-short-title.md`.
An ADR is proposed until the person explicitly approves it.
Only then may it be marked accepted.
The directory index at `docs/decisions/README.md` is maintained manually whenever an ADR is added or its status changes.
An ADR uses frontmatter that includes its ID, title, status, date, supersession fields, amendment fields, affected components, and relationship arrays.
Statuses are `proposed`, `accepted`, `rejected`, and `superseded`.
Commit references must use an actual immutable commit SHA when one exists.

A changed decision is recorded by a new ADR, in one of two ways.
A new ADR that replaces an earlier decision entirely names it in `supersedes`; the earlier record is retained and, once the new one is accepted, marked `superseded` with its `superseded_by` field set.
A new ADR that changes only some points of an earlier decision names it in `amends` and states, in its Decision section, exactly which points it changes and what they become.
An amended record keeps its status and stays in force on every point the amendment does not name.
Once the amendment is accepted, the amended record's `amended_by` field lists it, and the index shows the amendment beside the amended record.
The amended record's text is never edited; only its `amended_by` field changes, as `superseded_by` does for a superseded record.
A proposed or rejected amendment changes nothing in the record it names.

Amendments to one record accumulate; when they make the amended record hard to read correctly, a new ADR supersedes it in full, restating its current meaning.

## Alternatives considered

### Supersede in full for every change

This is what ADR-0001 allowed, but restating a large record to change one row risks accidental changes and renumbers every reference to it.

### Edit accepted records in place

This is simplest, but it loses the record of what was decided when, and why it changed.

### Keep amendments informal

ADR-0028 and ADR-0030 already declared amendments that governance did not define, so a reader could not know whether the amended record still applied.

## Consequences

A small change to part of an accepted decision gets a small record, and the amended record keeps its number.
A reader of an accepted record must check its `amended_by` field and the index before relying on it.
ADR-0001 is marked superseded, with `superseded_by: ADR-0031`, only when this record is accepted.
ADR-0028 and ADR-0030 name the records they change in `amends` and depend on this record being accepted first.
Existing records do not gain `amends` or `amended_by` fields until an amendment to them is accepted.

## Threshold examples

ADR-worthy decisions include choosing SQLite versus another persistence system, selecting an inference runtime, selecting a retrieval/index strategy, defining the document-provenance model, or changing a local-only security boundary.
Non-ADR decisions include renaming a variable, placing a test fixture, formatting code, adding a one-call helper, or making a localized bug fix that does not change system behavior or a public contract.

## Affected files and components

- `docs/decisions/`
- Project decision-review workflow
