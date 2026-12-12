---
id: ADR-0026
title: Scheduled vault refresh
status: accepted
date: 2026-09-26
supersedes:
  - ADR-0013
  - ADR-0016
superseded_by: null
affected_components:
  - src/hearth/runtime.py
  - src/hearth/service.py
  - src/hearth/store.py
  - src/hearth/cli.py
  - src/hearth/web.py
  - Hearth launchd routines
related_decisions:
  - ADR-0002
  - ADR-0004
  - ADR-0012
  - ADR-0027
  - ADR-0015
  - ADR-0018
  - ADR-0023
  - ADR-0024
related_commits: []
related_issues: []
related_design_notes:
  - docs/privacy.md
  - docs/architecture.md
  - docs/workbench-spec.md
---

# ADR-0026: Scheduled vault refresh

## Context

ADR-0013 keeps collection health diagnostic: Hearth never reindexes a changed source automatically.
ADR-0016 requires import to be a second explicit action against a reviewed preview, and it rules out watching and automatic reindexing.
ADR-0013 also requires any proposal that changes this to define its own retention, consent, repair, and deletion boundaries.

The vault is edited continuously in an editor such as Obsidian, and agents recall from it under ADR-0024.
A stale or missing vault note makes recall wrong, and running preview, import, and reindex after every edit is exactly what a person forgets.
On 2026-09-26 the person agreed that the vault may be refreshed on a schedule.

## Decision

ADR-0013 and ADR-0016 remain in force for every source root not marked as scheduled.
Their decisions are restated here.

### Freshness, restated from ADR-0013

At import and explicit reindex, Hearth records a SHA-256 fingerprint, byte size, and nanosecond modification time for each source in local SQLite.
It captures that state before extraction and checks it again after extraction.
If the source changes during extraction, the import fails before it replaces the existing provenance record.

`health` compares file size and modification time first.
It hashes only a source whose metadata changed, then reports one of three document-ID attention states when needed: source unavailable, source changed since import, or source needs baseline reindex.

Health remains diagnostic.
It never reindexes, removes, moves, renames, restores, or otherwise repairs a source automatically.
Normal health output includes the document ID, display name, and status, but not the canonical source path or stored text.

### Connected roots, restated from ADR-0016

The runtime profile owns an ordered `source_roots` list.
New and legacy profiles default to the current user's Desktop, Documents, and Downloads folders, and the person can replace that list with repeated `--source-root` options.

`sources preview` and the local web interface scan only profile-approved roots when the person explicitly requests a review.
Discovery accepts UTF-8 Markdown, text, and PDF files.
It skips hidden files and directories, symlinks, `node_modules`, `__pycache__`, `.hearth`, unsupported files, and paths already imported into the active knowledge base.
Discovery reads filenames and file metadata only.
It does not extract document text, change a source file, or create a database record.

Import requires a second explicit action against the reviewed in-memory preview.
Hearth revalidates that each reviewed file remains inside a connected root before import.
Successful batch imports rebuild the optional semantic index once after the batch.
Files that cannot be imported are reported by display name and reason without cancelling other reviewed files.

The browser receives root display names, availability, counts, and candidate display names only.
Canonical source paths remain inside the local service boundary.

### The scheduled exception

The person may mark a source root `"refresh": "scheduled"` in the profile.
For such a root, `hearth sources refresh` is a Hearth Knowledge operation, run by a launchd routine the person installs under ADR-0023:

- **Consent:** marking the root is standing consent to import, reindex, and remove records for supported files under it, and only the person edits the profile.
- **Import:** it imports new supported files found by the same discovery rules, without a preview.
- **Repair:** it reindexes documents whose source changed since import, lacks a baseline fingerprint, or is at an outdated chunking version under ADR-0018.
  It skips files modified within the two minutes before it runs until the next refresh, and the before-and-after fingerprint check still fails an import whose file changes during extraction.
- **Deletion:** it removes the record of a document whose file no longer exists, but only while the root itself is available.
  It never deletes, moves, or changes a file.
  If a refresh would remove more than 20 % of the root's records, it removes none, reports attention, and notifies the person, who can apply the removal by running `hearth sources refresh --allow-removals` themselves.
- **Retention:** nothing is copied; files are indexed in place as before, and a removed record returns by reimport if its file reappears.
- **Index:** the semantic index is rebuilt once after a refresh that changed anything.
- **Reporting:** each refresh records the display names it imported, reindexed, removed, skipped, and failed, and it notifies the person on failure or when the removal guard stops it.

The routine starts nightly before the queue drain, and the person can install a different schedule.

## Consequences

Vault edits made in any editor become searchable and available to recall after the next refresh, without a command.
A renamed vault note is removed and reimported under a new document ID, so citations to the old ID in earlier task records no longer resolve.
A deleted note leaves search after the next refresh, and a large reorganization needs one explicit refresh with `--allow-removals`.
An accidental edit is also indexed, so the vault's local Git history is how such a change is undone.
Every other root behaves exactly as before.
ADR-0013 and ADR-0016 are marked superseded when this decision is accepted.

## Alternatives considered

### Keep explicit review for the vault

Nothing changes, and recall serves stale or missing notes whenever the person forgets to refresh.

### A filesystem watcher

Changes would appear within seconds, but a watcher is an always-on process, which ADR-0023 excludes, and it reads files while an editor may still be writing them.

### Refresh every root on a schedule

Desktop, Documents, and Downloads hold files the person has not reviewed, which is why ADR-0016 separates scanning from importing for them.

### Mark missing files unavailable instead of removing their records

This is the safest choice, but every rename in an editor would leave a stale duplicate in search results.
