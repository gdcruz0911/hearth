---
id: ADR-0022
title: Workbench boundary
status: accepted
date: 2026-09-26
supersedes:
  - ADR-0021
superseded_by: null
amended_by:
  - ADR-0030
  - ADR-0035
  - ADR-0041
affected_components:
  - src/hearth/workbench/
  - src/hearth/cli.py
  - src/hearth/runtime.py
  - docs/privacy.md
  - README.md
related_decisions:
  - ADR-0006
  - ADR-0015
  - ADR-0020
  - ADR-0023
  - ADR-0024
  - ADR-0025
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-spec.md
---

# ADR-0022: Workbench boundary

## Context

Hearth is a local knowledge application whose code never sends a person's documents anywhere, whose searches return cited evidence or abstain, and whose every change is previewed and then applied by a person.
The workbench adds agent orchestration to the same project: it starts coding agents that send code and selected context to cloud providers, and it can show those agents' generated prose.
Those two kinds of code need different promises.
If they are mixed without a boundary, Hearth Knowledge can no longer truthfully make the promises it makes today, and a person cannot tell which part of the application can reach the network.

ADR-0021 decided that Hearth "generates no prose" and that reintroducing generation requires a new ADR.
The workbench's `ask` command and agent reports are generated prose, so that decision has to be restated for the part of Hearth it still governs.

## Decision

Hearth is one repository, one Python package, and one `hearth` command with two halves.

**Hearth Knowledge** is every existing module outside `src/hearth/workbench/`.
It keeps every current promise: its searches return retrieved evidence with citations or abstain, it generates no prose, and it performs no network request other than the consented model download in ADR-0020.
It never imports the workbench.

**The workbench** lives in `src/hearth/workbench/`.
It may start the provider command-line tools named in ADR-0025 and the local tools `git`, `gh`, `tmux`, `docker`, and `kubectl` as subprocesses.
It may make HTTPS requests only to TypeSafe for Jev and to the Telegram Bot API.
Any other network destination requires a new ADR.
What the workbench may send to each destination is decided by ADR-0024.

The halves meet in two places only:

- `src/hearth/cli.py` is the single composition root that may import both halves.
- The workbench reads knowledge through `HearthService` methods, and it changes the collection only through the same service methods a person's command uses.
  It never opens the SQLite database or index directory directly.

Generated prose exists only in workbench artifacts: task reports, board messages, and `ask` replies.
It is always labeled as agent output, shown with the cited evidence it relied on, and never stored as a Hearth Document unless a person promotes it into the vault, where it becomes a source the person has approved.
This restates ADR-0021 for Hearth Knowledge and supersedes it.
ADR-0021's allowance for a leftover `generator_model` profile setting is not carried forward, so a profile that contains it is rejected as an unsupported setting, like any other unknown field.

The loopback web interface from ADR-0015 remains a Hearth Knowledge interface.
Adding workbench actions to it requires a new ADR, because they would let a browser page trigger requests that leave the machine.

A test fails if any module outside `src/hearth/workbench/`, other than `src/hearth/cli.py`, imports the workbench.
`docs/privacy.md` and `README.md` state the two halves' promises separately.

## Consequences

Deleting `src/hearth/workbench/` leaves a complete, working Hearth Knowledge application with its current guarantees.
A person can check which code can reach the network by looking at one directory and one ADR.
Existing knowledge modules keep their paths, so current imports, tests, and ADR references stay valid.
`src/hearth/cli.py` grows; the workbench's subcommands can register from a module inside the workbench to keep it small.
The privacy documentation gains a second section and can no longer describe Hearth as a whole as offline.

## Alternatives considered

### A separate repository or package for the workbench

This isolates the halves most strongly, but it duplicates the runtime profile, installation, and command-line entry point for one person on one machine.
Because the boundary is enforced by a test, the workbench can still be extracted later without redesign.

### Workbench modules alongside the knowledge modules

This saves one directory, but the boundary would exist only in documentation, and the import test would need a hand-maintained list of modules.

### Moving the knowledge modules into `src/hearth/knowledge/`

This makes the layout symmetrical at the cost of changing every import, test, and ADR reference, without changing any behavior.

### A gateway, router, message broker, and separate workers

An earlier proposal placed these between the person and the agents.
On one machine they add network failures, retries, and distributed state without a benefit; task directories and subprocesses provide the same separation.
Running workers in containers or a cluster remains possible as an execution environment beneath this boundary.

### Keeping ADR-0021 and treating `ask` as outside Hearth

`ask` is a Hearth command, so describing its output as outside Hearth would make ADR-0021 inaccurate rather than preserve it.
