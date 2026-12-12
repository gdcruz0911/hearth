# Hearth Architecture

Hearth is a local Mac workbench for working across three official CLI subscriptions (Claude Code, Codex, and Gemini via `agy`), a shared Markdown notes and skills folder (`~/Hearth`), and a menu-bar usage monitor (Pulse).
Historical decision records (ADR-0001 through ADR-0052) are preserved in [docs/archive/decisions/](docs/archive/decisions/README.md).

## Core Invariants

1. **Official CLIs only.**
   Hearth runs the unmodified `claude`, `codex`, and `agy` binaries signed in with your own accounts.
   It never extracts tokens, scrapes sessions, or fakes third-party API auth.

2. **The human holds irreversible gates.**
   Agents never auto-merge to `main`, never silently edit your notes or settings, and never spawn hidden background daemons.
   Every irreversible change waits for an explicit action in the UI or terminal.

3. **Explicit outbound boundaries.**
   Hearth only sends a project's files and explicitly selected `~/Hearth` excerpts to providers allowed for that project.
   Prompts and transcripts are saved locally.

4. **Local-only app boundary.**
   The backend binds strictly to loopback (`127.0.0.1`) and requires an authenticated session cookie and header handed over a private pipe at launch.
   The Electron shell blocks arbitrary external navigation and subframes.

5. **Direct conversations first.**
   Direct conversations are the primary UI.
   Quitting stops active turns cleanly and preserves transcripts and unsent drafts across restarts.

6. **Fast local Markdown search.**
   SQLite FTS5 BM25 indexes `~/Hearth` Markdown notes cleanly with zero model loading or background RAM overhead.

7. **Usage is advisory, never a blocker.**
   Usage bars show plan limits honestly and warn when close to a cap, but Hearth never refuses to let you send a message.

## Decision Rule

Do not write formal ADRs for features, UI changes, or CLI flag quirks.
Put short code comments next to the code or add a brief entry in [docs/providers.md](docs/providers.md) for CLI behavior.
Only add or change a bullet in this file when a change alters a trust boundary—where private files or credentials go, or what runs without asking.
