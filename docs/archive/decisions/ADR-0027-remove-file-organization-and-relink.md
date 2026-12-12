---
id: ADR-0027
title: Remove file organization and relink
status: accepted
date: 2026-09-26
supersedes:
  - ADR-0012
  - ADR-0014
superseded_by: null
affected_components:
  - src/hearth/service.py
  - src/hearth/store.py
  - src/hearth/domain.py
  - src/hearth/cli.py
  - src/hearth/web.py
  - src/hearth/web_assets/app.js
  - CONTEXT.md
  - docs/privacy.md
  - docs/architecture.md
  - README.md
related_decisions:
  - ADR-0013
  - ADR-0015
  - ADR-0018
  - ADR-0023
  - ADR-0026
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-spec.md
---

# ADR-0027: Remove file organization and relink

## Context

ADR-0012 let Hearth rename or move one source file on the same volume, and ADR-0014 let it rebind an unavailable document to a replacement file with the same fingerprint.
Both were built for a Hearth that organized a person's files.
Since the workbench pivot, notes live in a vault edited with Obsidian or any editor, and files elsewhere are organized in Finder.
ADR-0026 refreshes the vault on a schedule, so a note renamed in an editor is removed and reimported without either feature.
Organize was also the only feature through which Hearth Knowledge changed a person's file.
On 2026-09-26 the person decided both features are no longer needed.

## Decision

The `organize` and `relink` commands, their web interface actions, their service and store methods, and their domain types are removed.
Hearth Knowledge never moves, renames, rewrites, or deletes a source file.

A source that moves outside a scheduled root is reported as unavailable by `health`, as ADR-0013 and ADR-0026 describe.
The person restores it, or removes its record and imports it from its new location.
Source fingerprints stay, because freshness attention uses them.

The web interface's native selection now serves import only, and the interface no longer renders canonical paths anywhere.
This narrows two sentences of ADR-0015 without changing its decision about the loopback interface.

The removed code, 397 lines of source and 167 lines of tests, remains in Git history.

## Consequences

Hearth's promise about files becomes absolute: it reads them and never changes them.
The web interface drops its folder chooser and its path-revealing previews.
A moved document is reimported under a new document ID, so earlier citations and task records that name the old ID no longer resolve, and a scanned PDF is run through OCR again.
The `Relink` and `Organize` glossary entries are removed from `CONTEXT.md`.
ADR-0012 and ADR-0014 are marked superseded when this decision is accepted.

## Alternatives considered

### Keep both

They work and are tested, but they maintain a file-changing surface and two concepts for workflows the person now performs in an editor or Finder.

### Keep relink only

Relink never changes a file, and it avoids re-running OCR on a moved scanned PDF.
Moves outside the vault are rare for one person, and reimporting gives the same searchable result, so the extra concept is not worth keeping.
