---
id: ADR-0036
title: Agent-written vault notes with attribution
status: accepted
date: 2026-10-06
supersedes: []
amends: []
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/tasks.py
  - src/hearth/workbench/recall.py
  - src/hearth/web_assets/
  - docs/workbench-plan.md
related_decisions:
  - ADR-0024
  - ADR-0026
  - ADR-0029
  - ADR-0032
  - ADR-0033
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0036: Agent-written vault notes with attribution

## Context

`hearth task promote` copies a finished task's report into `~/Hearth/reports/` for the person to edit; it never commits, so every commit in the vault's history is the person's.
On 2026-10-06 the person asked for agents to leave small notes in the vault, such as a lesson learned or a gotcha, and to see who wrote what, like contributions on GitHub.

Recall hands vault text to other agents under a heading that calls it the keeper's notes, so an agent's guess could come back as the person's knowledge, and a note planted by a prompt injection could spread.
The vault is the person's own: Hearth reads and records, but never changes what the person owns.
Recall reaches only the folders in `~/.hearth/recall.json`, which today are `projects`, `notes`, `reports`, and `daily` for Claude and Codex.

Four questions are easy to blur: whether a note is saved, who wrote it, whether the person accepted it, and which providers may read it.
This decision answers each separately.
Whether a note's claims are true is a fifth question; nothing in Hearth checks it, and recall already tells every agent that excerpts are not verified.

## Decision

### Saving: where agent notes live and how they are written

Agent notes are saved only in `~/Hearth/agent-notes/<provider>/`, one Markdown file per note.
An agent never edits or deletes an existing file anywhere in the vault.
To suggest a change to one of the person's notes, it writes a new note that links to it with a `[[wikilink]]` and says what to change; the person makes the change.

An implementer's report may end with a section `## Notes for the vault`, each note a `### Title` heading and its body.
`hearth task promote` previews these notes beside the report, and `--apply` writes them, so the person's one approval covers both.
Promote removes the `Notes for the vault` section from the report copy it writes to `reports/`, so each note exists only as its own file in `agent-notes/` and is never accepted along with the report.
Hearth, not the agent, writes the files; the agent never gets write access to the vault.
A note is skipped, and listed, if it fails the secret and private-path check (CODE-6), is over 4,000 characters, or its file name already exists; the others are still written.

### Origin: who wrote it

For every file it writes, including promoted reports, Hearth first appends an entry to `~/.hearth/vault-notes.jsonl` marked as intended, with a note ID, the path, provider, task, run, and the content's SHA-256; only then does it write the file, and it marks the entry written, then committed.
A crash at any step therefore leaves a recorded file, never an unattributed one; an intended entry whose file is missing is reported and never written again without a new `--apply`.
The file's front matter holds the same note ID as `hearth-note`, with `author`, `task`, `run`, and `written` for people and Obsidian.
That record, found by the note ID and falling back to path and hash, is the authority on origin; moving or editing a note does not change who first wrote it.
Only the person can remove the origin, by deleting the `hearth-note` line, because agents never edit existing files.

After writing, Hearth commits only the files it wrote, with the agent as Git author, for example `claude (Hearth task t-42) <claude@hearth.invalid>`, and the person's Git identity as committer.
It commits with explicit paths, so nothing else the person has changed or staged is included, and it refuses to commit while the vault is mid-merge or mid-rebase.
Git history is a convenience view; its rename detection matches by similarity and can lose a heavily edited note, so the record, not Git, decides origin.

If files are written but the commit fails, the record keeps them as uncommitted, and promote reports it.
Running `--apply` again commits a recorded file whose content still matches its hash, and never writes it again.
A recorded file that has changed since it was written is not committed under the agent's name; Hearth lists it for the person.

### Acceptance: whether the person vouches for it

A note is accepted when the person moves it into `notes/`.
A promoted report is accepted by `promote --apply` itself.
Acceptance never erases origin: an accepted agent note is still agent-written.

### Recall permission: which providers may read it

Saving or indexing a note grants no recall.
The scheduled vault refresh (ADR-0026) may index `agent-notes/`, and with the current recall roots no provider receives it.

Recall also filters by the record, whatever the roots say, so these hold even if the person later widens a provider's roots:

- An excerpt from a recorded note that is not accepted is never delivered.
- An excerpt from a recorded file whose task delivered recalled evidence is delivered to a provider only if that provider's current recall scope covers every folder ADR-0029 recorded for the task.

Missing information means refusal, never an unrestricted file:

- If the record cannot be read, no excerpt from `agent-notes/`, `reports/`, or `notes/` is delivered, and Hearth reports why.
- If a recorded file's task scope is missing or unreadable, its excerpts are refused, as ADR-0029 refuses a provider when coverage cannot be established.
- A file in `agent-notes/` or `reports/` with no record entry is refused, so reports promoted before this decision stop reaching agents until Hearth records them from the task named in their header, or the person moves them out.
- If a recorded file can no longer be found by its note ID, path, or hash, for example after the person removed its `hearth-note` line and edited it, Hearth reports its origin as lost, and until the person resolves it, no excerpt from `notes/` reaches a provider whose scope does not cover that file's task scope.

Accepted notes and promoted reports that pass the filter reach the providers whose recall roots include their folder, and recall labels each such excerpt with its origin and acceptance, for example "written by claude in task t-42, accepted by the keeper", never as the keeper's own words.

### Promoting from a task that received recall

An agent's report or note can carry recalled evidence, quoted or paraphrased, and promoting it into the vault makes it recallable later.
This decision does not let promotion widen who may receive that evidence; the recall filter above applies ADR-0029's scope rule to every later reader, and paraphrase is covered because the rule follows the task's recorded scope, not the text.
`promote` refuses a task whose recorded scope is not covered by every provider whose recall roots currently include `reports/`, and its preview names the providers that will be able to recall the promoted material.
The preview also lists any run of words copied from a delivered excerpt, by document and chunk, to inform the person's decision; that scan is advice, not the safeguard, because it cannot catch a paraphrase.

### Contributions

The dashboard may show a contribution view per author, built locally from the record, the vault's Git history, and the task records.
`cli.py` passes that data in; `web.py` does not run Git or import the workbench (CODE-1).

## Consequences

Agents can leave what they learned where Obsidian's graph and, once accepted, the next agent will find it, and the person can see who wrote each note even after moving or editing it.
The person's own notes are never touched, and accepting a note is one move.
The vault gains commits the person did not type, though each was approved through `promote --apply`.
Unaccepted notes pile up if the person never reviews them; the dashboard can show how many are waiting.
If the person deletes a note's `hearth-note` line and edits it, Hearth may lose track of it; it reports the lost origin and keeps the note's inherited restriction on all of `notes/` until the person resolves it.
Reports promoted before this decision stop reaching agents until they are recorded.
The promotion check is deliberately conservative: it refuses to save a report when any current reader of `reports/` lacks coverage, even though the recall filter alone would keep the report from that reader.
The filter depends on the record staying intact, so this keeps promoted material out of any folder whose readers lack coverage, rather than relying on the filter alone.

## Alternatives considered

### Write agent notes automatically when a task finishes

It would save one command, but the vault would change without the person's word.

### Decide origin and acceptance from the folder alone

Moving an accepted note into `notes/` would erase that an agent wrote it.

### Mark acceptance with `status: reviewed` in front matter

An agent's note can carry any front matter, so code could not trust it; a move by the person is a boundary Hearth can check.

### Let agents edit the person's notes and rely on Git to undo

Undo needs the person to notice first, and an edited note would be recalled as the person's own until they did.

### Track a separate verified state

Nothing in Hearth verifies a note's claims today, so the state would always read unverified; it can be added when a verifier for notes exists.
