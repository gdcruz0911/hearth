---
id: ADR-0049
title: Claude conversations with the keeper's own setup
status: proposed
date: 2026-10-31
supersedes: []
amends:
  - ADR-0041
  - ADR-0045
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/workbench/sessions.py
  - src/hearth/workbench/transcript.py
  - src/hearth/web_assets/sessions.js
  - tests/
related_decisions:
  - ADR-0023
  - ADR-0025
  - ADR-0041
  - ADR-0045
related_commits: []
related_issues: []
related_design_notes: []
---

# ADR-0049: Claude conversations with the keeper's own setup

## Context

On 2026-10-29 the keeper settled Hearth's direction: one window for working with Claude and Codex, a better GUI over their CLIs, not an orchestrator. The keeper is still learning, and mostly chats; they had been switching between the Claude app, the Codex app, and a browser.

Conversations (ADR-0041) ran Claude from the task tables: no user settings (`--setting-sources ""`), no MCP (`--strict-mcp-config`), six named tools, no auto memory, no personal CLAUDE.md. That made a conversation a weaker Claude than the keeper's terminal: no subagents, skills, plugins, or connectors. The keeper wants Opus to do its work with its subagents.

ADR-0045's approvals, the sandbox, and the protocol it designs are accepted but not built.

## Decision

This amends ADR-0041 (how an edit-mode Claude conversation is launched) and ADR-0045 (what such a conversation can do before approvals exist), under ADR-0031. Everything else in them stays in force. Tasks, reviewers, verifiers, read-only conversations, and Codex conversations keep their invocations exactly.

### A Claude conversation that edits runs with the keeper's own setup

- `sessions.CONVERSATION["claude"]` is `claude {options} -p --output-format stream-json --verbose --permission-mode acceptEdits --allowedTools "Bash({check} *)"`. Provider support stays data (ADR-0025): a table, no abstraction classes.
- The keeper's settings, CLAUDE.md, skills, plugins, hooks, MCP servers and connectors, auto memory, and subagents apply as in their terminal.
- It still runs in its own worktree, in its own process group with the run's marker, resumed with `--resume`.

- Tools that act beyond this Mac on their own are turned off with `--disallowedTools`: Artifact, ArtifactComments, ArtifactData, DesignSync, PushNotification, RemoteTrigger, CronCreate, CronDelete, ScheduleWakeup, SendMessage. They were not probed, because trying them would act.

What Claude can do without approvals, as measured on Claude Code 2.1.283 on 2026-10-31:
- edit files inside the worktree (acceptEdits);
- run the project's check, and commands Claude Code itself counts as read-only, inside the worktree;
- whatever allow rules the keeper's `~/.claude/settings.json` or the project's tracked `.claude/settings.json` grant. Both are empty today; an allow rule added there widens every conversation;
- start subagents, load skills, and run hooks;
- nothing else that needs permission: an MCP tool call, WebSearch, WebFetch, a read outside the worktree, a compound command such as `cat x && python3 -c …`, or any other command is refused, because `-p` has nobody to ask. Each refusal is in the result's `permission_denials`, and Hearth shows it under the turn with the command, path, or query asked for.

### Hearth refuses a turn after the agent changed Claude's configuration

A full-setup turn loads project configuration from the worktree. So before each send, Hearth reads every file under `.claude/` and `.mcp.json` on disk, ignored files included, and compares each one's contents and mode with the base commit's tree. It reads the files rather than Git's index, so an index flag such as skip-worktree cannot hide a change, and it hashes raw bytes, so a filter in the worktree's attributes cannot either. If anything differs, or Hearth cannot say, it refuses and asks for a new conversation. The existing `_tampered` refusal stays.

### The transcript shows subagents and skills as tool work

Only the main agent's own text is the reply. Text in a user event (a loaded skill, a subagent's prompt) and a subagent's own text are shown under the tool call that started them, without marking it finished. Each tool result is matched to its call by the call's id, because a subagent's own steps arrive between its start and its report. A subagent's tool calls are labeled as such.

## Consequences

- A conversation is as capable as the keeper's terminal for edits, subagents, and skills. Hearth's confinement of it is Claude Code's own working-folder rules plus `-p` refusing anything that needs approval. It is not a sandbox. Real confinement and approvals remain ADR-0045's work.
- Connected services (Gmail, Drive, Calendar, Notion) are visible to Claude in a conversation, but every call to them is refused until approvals exist.
- Auto memory is keyed by folder, so each conversation's worktree gets its own memory, not the keeper's project memory.
- `hearth recall` through the `hearth-recall` skill is a command that needs approval, so it is refused in a conversation for now.
- AskUserQuestion is not offered in `-p`, so Claude cannot ask a question mid-turn; it says so in its reply.
- The keeper's global CLAUDE.md now applies in conversations. In the real run it started an Opus review subagent on its own, so a turn can use more of the plan than before.
- The transcript change is shared, so task transcripts also show a user event's text as tool output.
- A project that runs clean, smudge, or line-ending filters on files under `.claude/` or on `.mcp.json` would have every turn refused, because the raw bytes differ from the stored ones. It fails closed; no project of the keeper's does this today.

## Verification

- Probes on 2026-10-31, Claude Code 2.1.283, in a scratch repository with the keeper's setup: a subagent created a file and the main agent checked it; a skill loaded; hooks ran without breaking the stream; a Notion call, `head ~/.zshrc`, and a Read of `~/.zshrc` were refused with a `permission_denied` event; `ls -la | wc -l` in the folder ran. Cleaned recordings are `tests/fixtures/public/providers/claude-print-2.1.283-subagent.jsonl` and `-denied.jsonl`.
- A real run through `sessions` on 2026-10-31: a subagent fixed a bug, Claude's own review subagent checked it, and a compound command was refused and recorded. WebSearch and WebFetch were refused in `-p`, and the disallowed tools were absent from the offered list.
- Tests with fakes cover the invocation, the configuration refusal, refusals shown, and the transcript in Python and in the desktop app.

## Alternatives considered

- **Keep the stripped invocation and add subagents only.** Rejected: skills and the keeper's own instructions are the point.
- **`@codex`: a message that has Codex check Claude's work read-only, in the same conversation.** Built in the first version of this slice, then removed by the keeper on 2026-11-05. To have Codex check work, the keeper opens a Codex conversation. OpenAI's Codex plugin for Claude Code also offers a read-only review, not tried here.
- **Build ADR-0045's approvals first.** Deferred: the keeper wanted the daily workflow first; approvals are the next slice.
