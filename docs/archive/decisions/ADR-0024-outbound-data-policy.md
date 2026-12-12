---
id: ADR-0024
title: Outbound data policy
status: accepted
date: 2026-09-26
supersedes:
  - ADR-0020
superseded_by: null
amended_by:
  - ADR-0030
  - ADR-0035
affected_components:
  - src/hearth/embedding.py
  - src/hearth/runtime.py
  - src/hearth/workbench/
  - docs/privacy.md
  - README.md
related_decisions:
  - ADR-0005
  - ADR-0008
  - ADR-0019
  - ADR-0022
  - ADR-0023
  - ADR-0025
related_commits: []
related_issues: []
related_design_notes:
  - docs/privacy.md
  - docs/workbench-spec.md
---

# ADR-0024: Outbound data policy

## Context

ADR-0020 separated two promises.
Its document boundary was absolute: document text, pages, chunks, embeddings, prompts, questions, answers, filenames, and source paths would never be transmitted, under any configuration.
Its network boundary allowed one request: a consented download of a named model.

ADR-0022 lets the workbench reach provider command-line tools, TypeSafe for Jev, Telegram, and GitHub.
The workbench is useful only if coding agents can read a project's code and selected notes, so an absolute document boundary cannot coexist with recall.
On 2026-09-26 the person agreed that Claude and Codex may receive excerpts from the whole vault, that Antigravity, the Google AI Pro provider, receives none until its data-use settings are checked, that notifications go through Telegram, and that pull requests go to GitHub.

## Decision

Hearth states its promises per half and per destination.

### Hearth Knowledge

Code outside `src/hearth/workbench/` never transmits document text, pages, chunks, embeddings, questions, results, filenames, or source paths.
Its only network request is a model download, restated unchanged from ADR-0020:

- The download names the model and its size, and it happens only after the person consents to that download at that moment.
- Consent covers one download and is not remembered.
- Declining leaves Hearth working on the explicit no-model path.
- Downloaded weights are verified against the expected fingerprint before use.
- `HF_HUB_OFFLINE=1` remains set for all inference.

Hearth performs no update check, telemetry, or error reporting anywhere.

### The workbench

The workbench sends only these kinds of data to these destinations:

| Destination | May receive | Never receives | Controlled by |
| --- | --- | --- | --- |
| Provider tools: `claude`, `codex`, `agy` | For a project that lists the provider: its worktree, briefs, board messages, check and CI output, and excerpts from that provider's recall roots | Other projects, sources outside its recall roots, the knowledge database, credentials, canonical source paths | The project's `providers` and per-provider `recall_roots` |
| The morning brief's provider | Email and calendar content read through that provider's own connectors | Projects and vault excerpts | The morning brief routine the person installs |
| TypeSafe, for Jev | Free-text request text and task goal text | Excerpts, code, brief context, email, calendar | The person's API key |
| Telegram | Task IDs, statuses, stop reasons, counts, and agent questions of up to 500 characters | Diffs, file contents, excerpts, email and calendar content | The configured chat ID |
| GitHub | For a project with `pr` enabled: `hearth/*` branches, and pull request titles and bodies with the goal, gate results, verifier claims, and reviewer verdict | Vault excerpts, local paths, receipts, email and calendar content | The project's `pr` |

Recall starts with the whole vault for Claude and Codex and nothing for Antigravity, until the person has checked Google's data-use settings for their plan.

Every prompt, Jev request, Telegram message, and pull request body that Hearth composes is saved in its task directory before it is sent.
Agents also read files in their worktree and send them to their provider as part of their work; the project's provider list, not the saved copy, governs that.

Credentials stay in each tool's own store or the macOS Keychain and never appear in a payload, task directory, image, or Git.

A new destination or a new kind of outbound data requires a new ADR.
Choosing which projects and providers use an existing kind is a profile change by the person.

`docs/privacy.md` and `README.md` describe Hearth Knowledge and the workbench in separate sections.

## Consequences

Hearth can no longer promise that documents never leave the machine.
It can promise which data goes where, under which setting, with a local copy of everything Hearth itself composed.
Excerpts, code, and email sent to a provider fall under that provider's terms for the person's plan.
Email and calendar content includes other people's messages, so the morning brief reads it without storing it in the vault or sending it on to Telegram.
A recall root set too broadly sends more than intended; the saved brief shows exactly what was included.
ADR-0020 is marked superseded when this decision is accepted.

## Alternatives considered

### Keep ADR-0020's absolute document boundary

Hearth Knowledge keeps it, but applied to the workbench it would leave agents with no notes, and recall would be impossible.

### Consent to each outbound request

Each request would be approved at the moment it is sent, which makes the unattended runs of ADR-0023 impossible.

### Allow every kind of data to every destination

This is simplest to implement, but it sends private notes and email to services that have no need for them.

### Local models only

This keeps all data on the machine, but a 16 GB Mac cannot run models that do coding-agent work well, as ADR-0025 records.
