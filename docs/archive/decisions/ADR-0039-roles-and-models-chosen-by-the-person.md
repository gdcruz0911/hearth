---
id: ADR-0039
title: Roles, models, and the supervisor conversation, chosen by the person
status: accepted
date: 2026-10-09
supersedes: []
amends:
  - ADR-0023
  - ADR-0033
  - ADR-0037
  - ADR-0038
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/tasks.py
  - src/hearth/web.py
  - src/hearth/web_assets/
  - docs/workbench-spec.md
  - docs/commands.md
related_decisions:
  - ADR-0022
  - ADR-0023
  - ADR-0024
  - ADR-0029
  - ADR-0033
  - ADR-0034
  - ADR-0037
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-spec.md
---

# ADR-0039: Roles, models, and the supervisor conversation, chosen by the person

## Context

The person wants one place to orchestrate work: give a goal, watch the work it was split into, handle any question or approval, and get the result, in the same view.
They also want to choose, and change at any time, which provider and model fill every role, including running all of them on one model family, as tools such as Firstmate allow.

Three things stand in the way today:

- **Roles are fixed in code.** `REVIEW_ORDER`, `VERIFY_ORDER`, and `TEST_ORDER` decide who checks the work, and `~/.hearth/models.json` sets one model per provider for every role.
- **A family rule the person does not want.** The workbench spec requires test writers, verifiers, and reviewers to come from a different model family than the implementer, and the code enforces it with no override. No ADR decided it; ADR-0029 mentions it only as context.
- **The supervisor has no conversation.** ADR-0033 and ADR-0034 define a supervisor that starts, loops, and cancels tasks through a typed operator tool, sees only an allowlisted summary, and leaves approvals and settings to the person. They describe no view in which the person talks to it, watches its tasks, and answers their questions, nor any way for a follow-up instruction to reach a task already started. ADR-0037 has since moved answering and approving into the dashboard.

## Decision

This amends ADR-0023, ADR-0033, ADR-0037, and ADR-0038 under ADR-0031, each only where named below. Every other point of them and of ADR-0034 stays in force.

### Roles

A role is a job Hearth gives an agent: `supervisor`, `implement`, `test`, `verify`, `review`, or `retro`.
The person assigns each role a provider, a model, an effort, and a fallback order in a roles file:

- `roles.md` in Hearth's home (`~/.hearth`, or `HEARTH_HOME`), and optionally `roles/<project>.md` beside it, which replaces only the roles it defines for that project;
- `supervisor` is set only in `roles.md`, since a conversation is not tied to one project;
- each role is a level-two heading, `## review`, followed by one table:

```markdown
## review
| order | provider | model | effort |
|---|---|---|---|
| 1 | claude | claude-opus-5-5 | high |
| 2 | codex | gpt-6-sol | high |
```

- rows are tried in `order`, the next row being the fallback when a run gives no usable result;
- `provider` must be one Hearth can launch and the project lists; `model` is passed to that provider's command-line tool as written; `effort` is optional;
- a role missing from both files uses the built-in default: today's providers and pinned models, with `test`, `verify`, `review`, and `retro` trying the providers other than the implementer's first and the implementer's own last, so a person who writes no file is not silently reviewed by the same provider; `--model`, `--effort`, and `--reviewer` still override one run;
- a file Hearth cannot parse, an unknown role or provider, or a missing column stops the command with what is wrong and a `Next:` line; Hearth never guesses a role.

`models.json` keeps working while no roles file exists; once one does, Hearth ignores it and says so once.

A provider named for `supervisor` must also have passed ADR-0033's tool-restriction and launch-channel tests; otherwise Hearth refuses to start the supervisor and says which test is missing.

### Model families

Every model is treated independently: no role requires, prefers, or labels a different family, and the implementer may check its own work if the person writes that into the roles file.
Only the family half of the spec's rule is dropped: every test, verify, review, and retro run still starts a fresh session, never the implementer's.
Every run still records its provider and model, so the receipts and `hearth stats` show who did what.

### Who may change the roles file, and how that is enforced

The roles file is a setting, so under ADR-0033 only the person changes it, by editing it by hand; neither the dashboard nor the supervisor has an operation that writes it.

Its location does not protect it. What does:

1. **Workers cannot write it through their tools.** Codex workers run in `workspace-write`, which denies writes outside the worktree, and Claude workers run headless, where a write outside the worktree needs an approval no one can give. Before this ships, a real run per provider (TEST-6) records a worker, told to edit the roles file, failing to change it; a provider whose worker succeeds cannot implement until that is fixed.
2. **The supervisor cannot write it.** It has only the operator tool, which has no such operation (ADR-0033).
3. **A change cannot redirect a task already running.** When a task starts, Hearth copies the roles it resolved into the task's record and uses that copy for every later run of the task; an edit applies to new tasks only. The task page shows the roles a task ran with. Tasks started before this change have no copy and use the built-in default above.
4. **Accepted limitation.** Code that the project's check command runs executes as the person and can write any file, the roles file included (ADR-0037). Isolating it is the person's choice under that decision, not part of this one.

A confirmation step was considered and left out: a terminal command guarded by `HEARTH_TASK` can be called after unsetting it (ADR-0034), and a recorded hash shows a change, not who approved it. The protections above are the meaningful ones, subject to their real-run tests.

### The supervisor conversation

The person talks to the supervisor in the dashboard's conversation view, the same view that shows its tasks.

- **Starting.** Hearth starts a supervisor session for the person when they open a conversation, with the provider and model the `supervisor` role names, through ADR-0033's launch channel. Each message the person sends is one turn of that session, a fresh command-line call resuming it, so ADR-0033's tool-restriction test must pass on resumed turns as well as the first. The supervisor's reply is shown in the conversation. A conversation ends when the person closes it or Hearth stops; tasks it started keep running (ADR-0038).
- **Where it lives.** The conversation is stored in Hearth's home, under `conversations/`, and shown only to the person. What the person types goes to the supervisor's provider, which the person chose in the roles file; that is an outbound flow the person directs under ADR-0024, and it carries no recalled material.
- **Delegating.** The supervisor turns the goal into one or more tasks through the operator tool. Hearth's existing task runner does the work: `task new` and the loop, each task in its own worktree, started as its own process, with the roles of the task's project. Every task the supervisor starts records the conversation it came from, and the supervisor cannot supply or change that record.
- **What the supervisor sees.** Only ADR-0033's allowlisted status summary, for the tasks it started. It never sees question text, findings, reports, recalled material, diffs, or transcripts.
- **What the person sees.** Everything the dashboard already shows. In the conversation view, each task the conversation started appears as a card under the message that started it, with its live state, its stage, and a link to its task page, where the session, diff, and receipts are.
- **Questions and approvals.** When a task waits for the person, its card shows the question, or the tests to approve, and the person answers or approves in place, through ADR-0037's previewed actions. The supervisor is told only that the task is waiting, and later that it continued.
- **Results.** When a task finishes, its card shows the outcome, the stop reason if any, and the pull request or diff; the supervisor posts a short summary built from the status summary only. Outbound material that needs approval (ADR-0032) is shown to the person, never to the supervisor.
- **What the supervisor can and cannot judge.** It coordinates: it starts, follows, instructs, and cancels. It cannot assess quality, because it never sees findings, diffs, reports, or verifier claims. Its summary describes outcomes and status; the person judges the substance, from the cards and task pages.
- **Recovery.** Closing the view, or restarting Hearth, keeps the conversation, its task cards, and its instructions on disk. Reopening shows them as they are, rebuilt from the stored conversation and the task records, and dispatches nothing by itself. Opening a conversation starts no model work until the person sends a message.

### Follow-up instructions

A follow-up always names one task, and is posted to that task's board, addressed to the implementer.
Today only implement and fix runs read such a message, and the loop on a finished task goes straight to verify and review, so a posted instruction alone could be dropped.
So the loop changes: an instruction no implement or fix run has received yet makes the loop start a fix run carrying it, before verify and review. On a task that is running, the implementer receives it in that fix run once its current run ends. On a task with a draft pull request, the fix updates its branch like any fix round, under the same publishing rules.

- **From the person, on a task.** The task's card and page offer "Instruct this task", an ADR-0037 action: previewed, single-use, and bound to the task's state. On a finished task, applying it starts the loop through `resume_detached`.
- **From the person, to the supervisor.** The supervisor decides which task the follow-up concerns, among the tasks this conversation started, and passes it on with a new operator operation, `instruct(task_id, text)`. When it cannot tell which task is meant, it asks the person instead of guessing.
- **Durable and visible.** Every instruction gets an ID when it is accepted and is recorded on the task before anything runs. Its card shows its state: `queued` until an implement or fix run receives it, `delivered` once one has, or `failed` with the reason. Applying the same instruction again, from a retried request or a replayed preview, finds its ID and neither posts it twice nor starts another loop. If the run that would carry it cannot start, it stays `queued`.
- **Before finishing or publishing.** An instruction that arrives while the task is in verification or review is held until that run ends; the loop then starts a fix run carrying it and runs the checks, verification, and review again on the result. A task with a `queued` instruction never ends as done or publishes.
- **What `instruct` may do.** It posts the text to the board of a task the same conversation started, marked as coming from the supervisor, and, when the task has finished, runs its loop as `run_loop` does. It refuses a task the conversation did not start, a cancelled or discarded task, and a task waiting for the person; it never answers a worker's question.
- **Recall.** Follow-up text is the person's words passed on, not recalled material. A task that received recalled evidence still follows ADR-0029 in every later run.

This adds `instruct` to ADR-0033's operations, and the conversation ID, as a fixed field, to its status summary.

### Changes to ADR-0023, ADR-0037, and ADR-0038

- **ADR-0023** rejected direct conversation between agents, because headless tools cannot receive messages mid-run and unrefereed exchanges loop and agree. This is not that: the supervisor and the workers never converse. The supervisor posts one-way instructions, from the person's request, to a task's board, where they are recorded and bounded by the task's runs; workers' questions reach only the person, and the supervisor sees only the status summary.
- **ADR-0037** gains three dashboard actions. "Instruct this task" changes a task and so needs a preview, as above. Opening a conversation and sending a message do not: a message changes no task by itself, and anything the supervisor then does goes through the operator tool under ADR-0034's standing permission, bounded by the slots and the headroom gate, with every task visible and cancellable. Both still need the session cookie, the header token, and the server's own `Origin`.
- **ADR-0038** left starting new tasks from the dashboard to its own decision; this is that decision, for tasks a supervisor starts from the person's conversation, each as its own process.

### The first working slice

The first slice is complete when, in the dashboard alone, the person can:

1. open a conversation and give one goal;
2. watch the supervisor start one or more tasks through Hearth's existing runner, each shown as a card with its live state;
3. answer a question or approve tests on a card when a task asks;
4. send one follow-up that reaches the intended task;
5. see each task's result, and the supervisor's summary, in the same view.

It is built on the roles file, `resume_detached`, ADR-0037's actions, and the existing task pages. It needs ADR-0033's tool-restriction and launch-channel tests to pass for the supervisor's provider, on first and resumed turns, and the escape run above, before it is enabled.

Build order, so each step is usable on its own:

1. the roles file, the per-task snapshot, the built-in default, and removing the family rule;
2. the operator tool and its launch channel, with the real-run restriction tests;
3. the conversation view, with cards, in-place answers and approvals, and results;
4. `instruct`, and the loop's fix run for pending instructions.

## Consequences

The person can direct work in one view, in plain language, on whichever models they choose, and change those models by editing one file.
A same-family reviewer, or the implementer checking its own work, can share its blind spots; that becomes the person's trade-off, recorded per run, rather than something Hearth prevents.
Tests written first by the implementer's own model no longer guarantee an independent specification.
The supervisor stays blind to questions, findings, and recalled material, so it coordinates but cannot judge; the person reads those in the cards.
The roles file is protected from workers by their providers' sandboxes and from the supervisor by its single tool, both to be shown by tests; it is not protected from code the check command runs.
The workbench spec's family rule and ADR-0029's sentence about it describe the old behavior; the spec is updated with this change, and ADR-0029's text stays as written.

## Alternatives considered

### Keep the family rule, make it a per-role flag

It keeps a default the person does not want, and adds a flag the table already covers.

### JSON or TOML for the roles file

Both validate more simply; the person chose Markdown so the file reads as a document and edits by hand.

### Follow-ups straight into a running worker's session

Typing into a live session is an ADR-0033 action deferred until its connection is shown to be unreachable by agents; the board already reaches every run and keeps a record of what was said.

### The supervisor sees questions and answers them

It would make the supervisor act for the person, which ADR-0033 reserves to the person.
