---
id: ADR-0033
title: Supervisor actions and the restricted operator interface
status: accepted
date: 2026-09-30
supersedes: []
amends: []
superseded_by: null
amended_by:
  - ADR-0037
affected_components:
  - src/hearth/workbench/
  - src/hearth/cli.py
  - src/hearth/web.py
related_decisions:
  - ADR-0015
  - ADR-0022
  - ADR-0023
  - ADR-0024
  - ADR-0029
  - ADR-0032
  - ADR-0034
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0033: Supervisor actions and the restricted operator interface

## Context

In v1 the person talks to one supervising agent, which starts and follows tasks, while a dashboard shows workers, results, and questions.
ADR-0023 forbids agents from starting other agents, and Hearth guards that only inside tasks, through `HEARTH_TASK`.
A supervisor runs outside any task, so without a restricted interface nothing but its instructions would stop it from running any Hearth command, including the approvals that belong to the person.
A dashboard or a terminal does not by itself prove that an action came from the person: an agent with a shell or a browser can call a local endpoint or open a terminal.
Task records hold agent-written questions, findings, and reports, and recall records name the documents excerpts came from; any of these can carry private knowledge, so the supervisor cannot simply read what the dashboard shows.

## Decision

This decision takes effect together with ADR-0034, which amends ADR-0023 to grant a supervisor dispatch authority; neither applies without the other.
It requires ADR-0029, whose permission rule governs what reaches each provider, and ADR-0032, whose approval governs publishing, to be accepted first, and ADR-0034 in turn requires ADR-0031.
Accepting this decision approves the design only: no supervisor is enabled until the tool-restriction and launch-channel tests described below pass for its provider.

### The supervisor and what it may do

A supervisor is an agent session that Hearth starts for the person, never one an agent starts.
Within the person's request, it may:

- list projects, with only their names, providers, and whether publishing and recall are enabled;
- read the operator status summary defined below;
- start a task on a project the person named or plainly meant, with a goal, a provider, `--recall` in either mode, and `--tests-first`;
- run the review loop on a task it started;
- cancel a task when the person asks it to.

It may not pass `--force` past the usage headroom, attach files, open interactive sessions, or change any setting.
It receives no private recall in v1: it works from the person's request, project metadata, and status; knowledge reaches workers only through `--recall`, recorded per provider under ADR-0029.
If supervisor recall is added later, its deliveries must be recorded and must take part in the permission check of every downstream task.

### What stays the person's alone

Only the person may:

- approve outbound material for publishing (ADR-0032) and publish by hand;
- approve tests written first;
- answer a worker's question;
- approve a retrospective's proposal;
- promote a report into the notes folder;
- discard a task's worktree and branch;
- change recall roots, projects, models, or any other setting;
- accept, reject, or amend a decision record.

### How the separation is enforced

The supervisor reaches Hearth only through a structured operator tool: a fixed set of typed operations, each with named parameters that Hearth validates, served to the supervisor's command-line tool as its only tool.
The operations are listing projects, reading the status summary, starting a task, running a task's loop, and cancelling a task; no operation takes a command line, so shell substitution, chained commands, and arbitrary arguments have nothing to act on.
Hearth starts the supervisor itself with an invocation that disables every built-in tool, including shell, file, browser, and network tools, and enables only the operator tool.
Whether each provider's command-line tool enforces that restriction is unverified until a real run shows that the supervisor cannot run a shell command, read a file, or make a request outside the operator tool (TEST-6); a provider that fails cannot be the supervisor.

Operator authority comes only from Hearth's launch channel.
When Hearth starts a supervisor session, it creates the operator tool's channel for that session alone, and the tool accepts a call only when it arrives through that channel.
An environment marker, a role or identity the caller supplies, and any field in a task record grant no authority.
A worker, or any other process, that calls the tool's command or endpoint directly is refused; before the tool is used, a test shows that such a call fails.
Hearth also sets a marker in the supervisor's environment, and every operation reserved for the person refuses while it is present; the marker is a second check, not the boundary.
The instructions the supervisor receives describe these rules; they enforce nothing.

Starting a task or running its loop begins the work and returns promptly with the task's status summary, so the supervisor stays available while the work runs.
Every operation returns only the operator status summary of the tasks it touched, never a command's output.
When a task's loop reaches publishing, the rules are the same as for the person's own loop: a task that received no recalled evidence is pushed as a draft pull request, after every gate passes, under the project's standing `pr` permission (ADR-0023); a task that received recalled evidence stops for the person's approval under ADR-0032, and the outbound material and approval code are shown only to the person, never returned to the supervisor.
Approving outbound material stays exclusively the person's, however publishing is reached.

The person performs reserved operations in their own terminal in v1.
Dashboard approvals stay disabled until their mechanism is decided and shown, by a test, to be unreachable by an agent that tries to use it.

### The operator status summary

The supervisor sees an allowlisted summary, not the dashboard's task JSON.
Per task it holds: ID, project, status, stage, whether it is queued, the stop reason, whether a question is open, the active run's role and provider, the review verdict, whether a pull request exists, and when it was created and finished.
Hearth records, on the task, that it was started through a supervisor's operator channel; the supervisor cannot supply or change that record.
The summary holds the goal text only for a task that record shows the supervisor started; for any other task the goal is withheld, because it may contain private material.
Stop reasons and review verdicts are fixed values from Hearth's own list; an unknown value is reported as `other`, never as text copied from agent output.
It also holds slot use per kind.
It never holds question text, review findings, reports, verifier claims, outbound material, approval codes, recall folder or document names, artifact paths, or artifact contents.
The allowlist is enforced where the summary is built, and a field is added only by amending this decision.

### When a worker needs the person

When a task has an open question, the supervisor tells the person which task is waiting and directs them to the dashboard, which shows the question.
In v1 the person answers it in their own terminal, like every other reserved operation, until dashboard authorization is implemented and tested.
The supervisor never sees the question's text and never answers it.

## Consequences

The person can direct work in plain language without learning Hearth's commands, while approvals and settings stay out of the supervisor's reach.
The supervisor coordinates with less information than the dashboard shows, so it cannot judge a worker's question or findings; the person reads those.
The separation depends on the supervisor's command-line tool enforcing its tool restriction and on the launch channel refusing other callers; both are unverified for every provider until their tests pass.
"Within the person's request" cannot be fully enforced: the supervisor could start a task the person did not ask for, bounded by the slots, the usage headroom, and every task being visible and cancellable in the dashboard.
Dashboard actions that start or cancel tasks send work to providers, so they fall under ADR-0022 and ADR-0024 like the same commands in a terminal.

## Alternatives considered

### A supervisor with a general shell, restrained by its instructions

Instructions do not enforce anything, and a shell reaches every reserved operation and every private file.

### A shell command pattern such as "only run `hearth operator`"

A command line can carry substitutions, chained commands, and arbitrary arguments, so a pattern over it is not a boundary.

### Showing the supervisor the dashboard's task JSON

Questions, findings, reports, and document names can carry recalled knowledge to the supervisor's provider outside ADR-0029's records.

### Build a supervisor runtime into Hearth

An existing command-line session with a restricted invocation gives the same interaction without a new agent runtime, as ADR-0025 prefers.
