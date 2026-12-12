---
id: ADR-0048
title: Owning a crashed turn's shell by record, not by marker
status: accepted
date: 2026-10-28
supersedes: []
amends:
  - ADR-0045
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/tasks.py
  - docs/adr-0045-verification.md
related_decisions:
  - ADR-0031
  - ADR-0041
  - ADR-0045
  - ADR-0046
related_commits:
  - 7b956b6
related_issues: []
related_design_notes:
  - docs/adr-0045-verification.md
---

# ADR-0048: Owning a crashed turn's shell by record, not by marker

## Context

ADR-0045's verification item 3 checks what is left after the Claude CLI crashes mid-command:

> After SIGKILL of the CLI, `tasks._stop_pid` plus `_sweep` by the recorded identity and marker leaves nothing. The wrapper is shown to carry `HEARTH_RUN`, since after a crash the marker is the only way to find it.

On 2026-10-20 this check failed on both of its conditions ([docs/adr-0045-verification.md](../adr-0045-verification.md), check 3).

### Why the marker cannot be shown

Claude Code runs each command through `/bin/zsh -c …`, in a process group of its own. macOS does not show the environment of its own programs, such as `/bin/zsh`, `/bin/sh` and `/bin/sleep`, to other processes. So `HEARTH_RUN` is never readable on the wrapper. With the system shells Claude Code uses today, the marker clause cannot pass on macOS.

### What happened without it

After the CLI was killed, a chained command's wrapper (`a; b; c`) survived the sweep. It was reported only as working in the folder, and it went on to run `b` and `c`. This was a defect in Hearth's existing crash cleanup, for tasks and edit-mode conversations alike, not something ADR-0045 introduced.

### The fix that shipped

PR #107 (7b956b6, released in `v0.5.2`) gives Hearth a record of ownership that does not depend on reading the environment:

- While a run's agent lives, a thread lists processes, sleeping 0.25 s between listings, and appends each new process below the agent to the run's `descendants` file, by process ID and start time.
- A stop after the agent is gone, through `_stop_leader` or `_sweep`, also ends each recorded process that still has its recorded start time and started no earlier than the agent, and everything below it.
- The keeper's rule is unchanged: processes found only by folder and start time are reported, never stopped. A recorded process is stopped because it was seen below the agent, not because of where it works.

With this fix, the real gate run (`gate.py crash-chain`, Claude Code 2.1.283, sandbox on) left nothing after a SIGKILL of the CLI. The cleanup report was empty, and the chained command never ran. The run is `~/hearth-boundary-20261020/runs/gate-crash-chain-20261021-193822`. In that run the harness started the recording itself, as `sessions.send` does. The marker clause still fails, because the wrapper still carries no readable marker.

An outside review on 2026-10-27 asked that the pass condition change through an amendment under ADR-0031, naming recorded ownership and the polling limits, rather than be read as passed.

## Decision

Under ADR-0031, this amends only verification item 3 of ADR-0045. Everything else in ADR-0045 and ADR-0046 stays in force, including the gate: the approvals build waits until every check passes.

### What item 3 now requires

After SIGKILL of the CLI during an approved chained command, `tasks._stop_pid` plus `_sweep` leave nothing running. Hearth finds what to stop in three ways:
- the recorded identity of the agent and its group;
- the `HEARTH_RUN` marker, where it can be read;
- the run's recorded descendants.

The wrapper does not need to carry a readable marker. It is the run's because it was recorded below the agent while the agent lived, and it still has its recorded start time.

It passes when all of these hold:
- nothing from the turn is left running;
- the cleanup report is empty;
- no command of the chain starts after the sweep.

### Limits accepted with it

The record is made by polling, so it holds only processes that were below the agent at one of the polls. A process never seen there is not the run's by record, and is stopped only if it carries a readable marker.

The interval is approximate. Each round sleeps 0.25 s and then lists every process, which takes extra time (about 10 ms with 620 processes), and a failed listing while the agent lives skips that round. So the gap between two looks can be longer than 0.25 s, and has no fixed bound.

A process can go unrecorded when it:
- **started just before the crash.** A command started after the last look before the agent died may not be recorded. Once the agent is gone, it is no longer below anything Hearth knows.
- **moved out from under the agent between two looks.** A double fork, such as `(setsid long-command &)`, whose middle process exits before the next look leaves its child under launchd, never recorded at any point in the turn.
- **started after the backend died.** Recording runs in the backend, so nothing is recorded while it is down. Recovery at the next start still stops what was recorded earlier.
- **started after recording ended.** Recording ends when the agent's ID no longer leads its group with its recorded start time, or when the process listing fails after the agent has gone. It also ends, silently, if writing the `descendants` file fails: the run goes on unrecorded, and nothing says so.

An unrecorded, unmarked process is not always reported. Cleanup reports a process it cannot prove is the run's only when it is still working in the turn's folder. One that has changed folders survives with an empty cleanup report.

These limits are not only about crashes. Stop while the agent lives ends what is below the agent and in its groups, plus what was recorded or is marked. A process that already left the agent's tree between two looks, unrecorded and without a readable marker, survives Stop too, under the same reporting rule.

### The run that counts

Item 3 runs again with the rest of the gate, through the gate harness against current `main`, which includes #107. It covers the installed Claude Code and the Claude desktop app's bundled binary, under the sandbox settings of ADR-0045 and ADR-0046. The 2026-10-21 run on the #107 branch is evidence for this decision, not the gate result.

The harness starts the recording itself, so item 3 alone does not prove the shipped launch records. ADR-0045's fake-only implementation tests therefore gain one: the edit-mode stream-json launch starts the same recording, and after a fake agent is SIGKILLed, its unmarked chained shell is stopped and the next command never runs.

### Amendments

ADR-0045, verification item 3:
- **"by the recorded identity and marker"** becomes: by the recorded identity, the marker where it can be read, and the run's recorded descendants.
- **"The wrapper is shown to carry `HEARTH_RUN`, since after a crash the marker is the only way to find it."** is replaced by: the wrapper is owned because it was recorded below the agent while the agent lived, and the polling limits above are accepted.

## Alternatives considered

### Keep the marker clause

Item 3 could never pass on macOS, so the approvals build would stay on hold for a reason unrelated to approvals.

### Stop what works in the folder

This would find the wrapper whenever it works in the turn's folder. The keeper ruled on 2026-10-18 that such matches prove no ownership: another conversation, the keeper's own shell, or a check could be working there. They stay report-only.

### Run commands through a shell whose environment can be read

Pointing Claude Code at a shell that isn't one of macOS's own programs might make the marker readable again. It would add launcher glue to every Claude turn, depend on how Claude Code picks its shell, and miss the `/bin/sh` and other system programs a command starts itself. This was not tried.

### Track processes by events instead of polling

Event-based tracking would close the polling gap. It was not evaluated, and would need its own record if the gap turns out to matter.

## Consequences

ADR-0045's item 3 can pass on macOS without weakening the keeper's ownership rule.

A command started just before a crash, one that leaves the agent's tree between two looks, or any process of a turn whose recording ended early can keep running after a crash or a Stop. Hearth reports it as working in the folder only while it works there; one that has changed folders survives with an empty cleanup report. Before #107, the same was true of every unmarked process outside the agent's tree after a crash.

A cleanup report that is empty therefore means nothing Hearth could prove was the turn's is left. It does not prove that nothing the turn started is running.

ADR-0046's host check needs nothing more. It is its own recorded group leader, and since ADR-0047 it records what its `/bin/sh` starts in the same way.

`docs/adr-0045-verification.md` records the item 3 result against this wording once the gate runs again.

The keeper accepted this record on 2026-10-28. ADR-0045's `amended_by` lists it, and the index shows it beside ADR-0045.
