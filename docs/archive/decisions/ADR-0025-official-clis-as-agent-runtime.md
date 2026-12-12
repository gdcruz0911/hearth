---
id: ADR-0025
title: Official command-line tools as the agent runtime
status: accepted
date: 2026-09-26
supersedes: null
superseded_by: null
amended_by:
  - ADR-0041
  - ADR-0045
affected_components:
  - src/hearth/workbench/
  - docker/worker.Dockerfile
related_decisions:
  - ADR-0022
  - ADR-0024
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-spec.md
---

# ADR-0025: Official command-line tools as the agent runtime

## Context

The person has three consumer subscriptions: Claude Pro, ChatGPT Plus, and Google AI Pro.
They have no API credits.
A subscription can be used only through its provider's own applications, including the command-line tools `claude`, `codex`, and `agy`, each of which has a documented non-interactive mode.
Google's own Gemini CLI stopped serving Google AI Pro accounts on 2026-06-18, and the Antigravity CLI (`agy`) replaced it; Google staff stated that running the official, unmodified `agy` headlessly from a local orchestrator is allowed on a personal AI Pro account.
The providers are named `claude`, `codex`, and `antigravity` after the plan whose limits a run spends, because `agy` also runs Claude and GPT-OSS models on the Google plan.

Most agent frameworks and SDKs, including the Claude Agent SDK, the OpenAI Agents SDK, LangGraph, CrewAI, and AutoGen, call model APIs with API keys and bill per token.
Anthropic's Claude Code legal and compliance page reserves subscription sign-in for ordinary use of Claude Code and Anthropic's own applications.
It requires API keys for products built on the Agent SDK, and it forbids developers from collecting, storing, or intermediating Claude sign-in credentials or session tokens.
It still permits a person to sign in to the unmodified Claude Code binary with their own subscription, including where that binary runs in hosted infrastructure.
Since April 2026, third-party tools that reuse Claude subscription sign-in have been blocked.

The provider tools already implement the agent loop, file editing, command execution, sandboxing, context management, skills, and MCP connectors, and they improve without work from this project.

## Decision

Every agent run is a subprocess of an official, unmodified provider command-line tool: `claude`, `codex`, or `agy`.
Each tool is signed in through its provider's own sign-in flow with the person's own account.

Hearth never calls a model API directly for an agent run.
It never reads, copies, refreshes, or transmits a provider tool's stored credentials.
It passes a credential only to the official binary that owns it, through a mechanism that provider supports: a token from `claude setup-token` in `CLAUDE_CODE_OAUTH_TOKEN`, or Codex's own `auth.json`, mounted into the worker container. `agy` keeps its sign-in in the operating system's keyring, so it runs on the host until it has a supported way to sign in inside a container.
No SDK is used with subscription credentials.

Provider support is data: a table from provider and role to an argument list.
Only four results are normalized from each run: exit code, final text, session ID, and token usage when reported.
No provider abstraction classes are written.

At most three agent runs are active at once, and at most two per provider.
These are starting values that keep use individual and fit 16 GB of memory.

The worker container pins each tool's version.
Recorded, synthetic event fixtures are re-checked whenever a pinned version changes.

If a provider's terms or tool stop permitting non-interactive use of a subscription, that provider's rows are disabled.
Hearth does not work around such a change, for example by extracting a sign-in token.

## Consequences

Agent work costs nothing beyond the three subscriptions, and each subscription's usage limits are the only budget.
Hearth gains each tool's features, such as skills, MCP connectors, worktrees, and sandboxes, without implementing them.
Hearth cannot send a message into a run while it is working, which is why agents communicate through the task board between runs.
Each tool behaves differently, and output formats and flags can change between versions, so a provider upgrade needs a smoke test before pinning.
Model choice, system prompts, and loop internals are limited to what each tool exposes, such as model flags, appended instructions, and `AGENTS.md`.
Adding an API-key runner later, if API credits become available, is a new row and an amendment to this decision rather than a redesign.

## Alternatives considered

### API keys with an agent SDK or framework

This gives full control over the loop, streaming input, and tool definitions, and it is the supported route for building products.
It bills per token on top of the subscriptions already paid for.

### A third-party harness signed in with a subscription

Tools such as OpenCode support several providers in one interface.
For Claude, this use is prohibited and blocked, and it risks the person's account.

### Local models through MLX

Local models are free and private, but a 16 GB M4 cannot run a model that performs coding-agent work well.
A local model may still serve narrow Tier 2 answers later under its own decision.

### Driving the interactive tools through tmux keystrokes

This works without non-interactive modes, but it depends on scraping terminal screens, which breaks on any interface change.
All three tools provide a documented non-interactive mode instead.
