---
id: ADR-0035
title: Google Calendar alerts and read-only mail for the morning brief
status: accepted
date: 2026-10-06
supersedes: []
amends:
  - ADR-0022
  - ADR-0024
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/
  - docs/workbench-plan.md
  - docs/workbench-spec.md
related_decisions:
  - ADR-0022
  - ADR-0024
  - ADR-0030
  - ADR-0031
  - ADR-0033
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
---

# ADR-0035: Google Calendar alerts and read-only mail for the morning brief

## Context

ADR-0030 removed Telegram, so a task that needs the person waits until they look at the Mac.
It also requires any new messaging destination to say how an outbound message is kept from carrying recalled note excerpts.

On 2026-10-06 the person asked for alerts on their phone, in a planner with a calendar view, and for the morning brief (plan Phase 12) to find deadlines in their email.
The mail they want read is on a second Google account, not the one connected to their Claude account, so Claude's Google Workspace connector cannot reach it.
That connector also acts only inside a conversation, and its event tool can add attendees, which makes Google email them: an agent reading untrusted mail with that tool could send mail content to a stranger.

Google offers two narrow scopes that fit: `gmail.readonly`, which cannot send, change, or delete mail, and `calendar.app.created`, which lets an app create its own secondary calendars and create, change, and delete events only on them.
The scopes bound what Google allows; anything narrower than that is a rule Hearth's own code must keep.

## Decision

This amends ADR-0022 and ADR-0024 under ADR-0031 and changes only these points:
ADR-0022's list of permitted HTTPS destinations, and ADR-0024's destination table and its morning brief row.
Every other point of both records stays in force.

### One Google account, two scopes

The workbench may make HTTPS requests to Google's OAuth endpoints, the Gmail API, and the Google Calendar API, for one Google account the person names in the profile: the brief account.
It requests only `gmail.readonly` and `calendar.app.created`; any other scope requires a new ADR.
The person signs in once through a loopback redirect, with an OAuth client in their own Google Cloud project published to Production so its tokens do not expire after 7 days; they accept Google's unverified-app warning for their own app.
Tokens live in the macOS Keychain, and disconnecting deletes them there.

### Reading mail

Hearth's code fetches recent messages from the brief account and puts them in the brief run's prompt.
The brief run has no tools, no recall, no vault, and no worktree, and its only output is a list of suggestions: a title, a date and optional time, and the ID of the message it came from.
Mail is never written to the vault and never reaches a recall root.

### Where mail may be kept, and for how long

Other people's mail may exist on the Mac only in the brief run's directory: its `prompt.md`, `events.jsonl`, `stderr.txt`, and parsed output.
The brief runs Claude with `--no-session-persistence`, so the command-line tool keeps no session of its own; before the routine is enabled, a test must show that no session file appears.
Hearth deletes the raw mail and the run's unchecked output when the run ends, whether it succeeds, fails, or is cancelled, and on its next start deletes any left by a crash.

Two things stay, in a local ledger:

- Checked suggestions (title, date, sender, message ID, and event ID), which are derived from mail; they are deleted 30 days after their event's date.
- Processed message IDs and event IDs, with counts and the prompt's hash, which hold no mail text and are kept while the routine is enabled.

This is local cleanup only: the provider keeps what it received under the person's plan terms, which Hearth cannot delete.

### Writing the calendar

Only Hearth's code writes to Google Calendar, never an agent.
Google's scope would let Hearth change and delete events on its calendar; Hearth's request builder only creates events, never edits, moves, or deletes one, and never sets attendees or conferencing; a test must enforce this before the first event is written.
Hearth stores the ID of the calendar it created and writes only to that ID; the name Hearth is only a label.

A suggestion becomes an event only if:

- its message ID belongs to the batch Hearth fetched for this run;
- its title is at most 80 characters;
- its date is today or later; a suggestion with a time is a timed event in the Mac's time zone, and one without is an all-day event.

At most 10 events are created per run; the rest wait on the dashboard.
The event's description is the sender's address, a link to the message, and the words "unverified: suggested by an agent from email"; the checks above confirm the suggestion's shape and source, not that the deadline is real.
A suggestion that fails a check is shown on the dashboard instead, as a message that needs attention.
Turning the brief routine on is the person's approval for it to create these events without asking each time.

One message may produce several events, one per deadline, and each message is processed once: Hearth leaves out of every later batch any message whose ID is in the ledger, so a later run cannot rephrase a deadline into a second event.
When a suggestion passes its checks, Hearth gives it an event ID from the message ID and the suggestion's position in that message, and saves the complete event in the ledger before sending it.
The ledger keeps each deadline's identity stable, so a later run can never regenerate it as a different event.
When an insert's outcome is uncertain, such as a crash or a lost response, Hearth first looks the saved event ID up on its calendar: if the event exists, the insert is marked done; if Google confirms it does not, Hearth resends the saved event, never a regenerated one; if Hearth cannot establish either, the event stays pending and is shown on the dashboard, and Hearth does not send it again until it can.
A refusal because the ID already exists is also treated as done.
Google does not guarantee that refusal at creation time, so this narrows duplicates to a rare race but does not promise none.

A task alert is an event starting a minute after it is created, with a popup reminder, built only from these fields of ADR-0033's status summary: task ID, project, status, stop reason, and whether a question is open.
It never holds the goal, question text, findings, reports, or anything an agent wrote.
Its event ID comes from the task ID and the time Hearth recorded the transition, so each transition makes one alert, and a task that waits, runs, and waits again alerts twice.

### How alerts stay free of note excerpts

The run that writes suggestions never sees recall or the vault, and task alerts are composed by code from fixed fields.
No text that an agent with recall wrote can reach the calendar.

### Destination table

ADR-0024's table gains this row, and its morning brief row's source changes from the provider's connectors to Hearth's read-only fetch:

| Destination | May receive | Never receives | Controlled by |
| --- | --- | --- | --- |
| Google Calendar, the brief account's Hearth calendar | Event titles and dates from email suggestions, with sender and message link; task alerts from the fields above | Vault excerpts, goals, question text, code, agent output other than a checked suggestion | The profile's brief account and the person's Google consent |

## Consequences

The person gets phone alerts and a calendar view through the Google Calendar app on any phone, with no new company: Google already holds the mail.
Email deadlines and task alerts appear on the brief account's calendar; the person's main calendar does not see them unless they share it.
Hearth carries an OAuth client, a token, and two HTTP clients, written with the standard library.
A malicious or mistaken email can still produce a misleading event, such as an invented or quoted date; every event is labeled unverified, its sender and link let the person check it, and it cannot invite anyone.
Raw mail leaves no lasting copy on the Mac; checked suggestions stay for 30 days after their date, and a copy of the mail stays with the provider that ran the brief.
A duplicate event remains possible in a rare race that Google's API does not rule out; the person deletes it by hand.
How fast an alert reaches the phone is untested.
Google may change its rules for unverified Production apps or for `gmail.readonly`; if the token starts expiring, alerts stop and Hearth reports it.

## Alternatives considered

### Claude's Google Workspace connector

It reaches the person's main account, not the brief account, acts only inside a conversation, and its write tools can invite attendees.
It stays the way the person plans in chat.

### Forward the brief account's mail to the main account

No code, but it copies more mail to another inbox and still depends on the connector for unattended reads.

### Apple Reminders, TickTick, or Todoist

Reminders runs only on Apple devices and has no calendar view; TickTick and Todoist would send email-derived titles to a company that does not already hold the mail.

### Give the brief agent calendar write tools

An agent reading untrusted mail would hold a tool that sends messages and changes the person's calendar.
