# Agent Instructions

Codex and the Antigravity CLI (`agy`) read this file directly; Claude Code reads it through [CLAUDE.md](CLAUDE.md).
This is Hearth's single source of truth for setup, trust boundaries, domain words, and working rules.
Design and command conventions here are living foundations meant to evolve as Hearth grows; the trust boundaries below are the hard guardrails.

## Setup and Checks

- Set up Python: `python3 -m venv .venv` and `.venv/bin/python -m pip install -e .`
- Run Python tests before finishing: `PYTHONPATH=src .venv/bin/python -m unittest discover -s tests`
- Run desktop TypeScript check / tests when touching `desktop/`: `npm --prefix desktop run build` and `npm --prefix desktop test`
- Launch Hearth locally against your checkout during development: `npm --prefix desktop run dev`

## Trust Boundaries

1. **Official CLIs only.** Run unmodified `claude`, `codex`, and `agy` signed in with the keeper's own accounts; never extract tokens or fake third-party API auth.
2. **The person holds irreversible gates.** Agents never auto-merge to `main`, never silently edit notes or settings, and never spawn hidden background daemons.
3. **Explicit outbound boundaries.** Send only a project's files and explicitly chosen `~/Hearth` excerpts to providers allowed for that project; save prompts and transcripts locally.
4. **Local-only app boundary.** The backend binds strictly to loopback (`127.0.0.1`) with an authenticated session cookie and header passed over a private pipe; Electron blocks external navigation and subframes.
5. **Direct conversations first.** Conversations are the primary UI; quitting stops active turns cleanly and preserves transcripts and unsent drafts.
6. **Fast local Markdown search.** SQLite FTS5 BM25 indexes `~/Hearth` Markdown notes with zero model loading or background RAM overhead.
7. **Usage is advisory, never a blocker.** Show plan limits honestly and warn when near a cap, but never refuse to let the keeper send a message.

**Decision rule:** Do not write formal ADRs for features, UI changes, or CLI flag quirks.
Put short comments next to the code, record verified CLI behavior in [docs/providers.md](docs/providers.md), and update this section only when a trust boundary changes.

## Domain Words

- **Keeper:** The person Hearth serves and the owner of its work, settings, and memory.
- **Workspace:** The keeper's working context (a project folder—Git or non-Git—or a personal note space).
- **Conversation:** A durable chat with the keeper, its messages, and links to work or diffs produced in it.
- **Session:** One agent's continuity through a specific CLI; changing providers starts a new session via an explicit **Handoff**.
- **CLI / Provider / Model:** The installed binary (`claude`, `codex`, `agy`), the subscription/disclosure boundary (`claude`, `codex`, `antigravity`), and the model ID requested.
- **Memory:** Keeper-approved notes in `~/Hearth`, distinct from unaccepted agent output.
- **Pulse:** Menu-bar and in-app view of subscription limits and active/waiting conversations.

## Working Rules

- **Code & dependencies:** Prefer the standard library or an existing dependency; keep provider differences in data tables and small extractors rather than class hierarchies.
- **Defensive & dynamic:** Parse external CLI/API JSON defensively (any field may be missing or `null`), and never hardcode model catalogs, provider lists, or usage thresholds—read them from the CLI or config.
- **Privacy & Git hygiene:** Never commit private data, credentials, prompts, or real local `/Users/...` paths. Stage files by explicit path, inspect `git diff --cached --stat` before committing, and never use `git commit -a`.
- **Branches & ownership:** You may commit and push to your own branch and open a pull request without asking; merges, tags, installs, and branch deletion stay with the person. When running parallel agents, honor the file lock in your brief strictly.
- **Testing:** Write deterministic tests first where practical, never call real providers in unit tests, and never weaken or skip unrelated tests to get green. Run one real CLI probe when adding or changing an external CLI invocation. Keep Electron test launches hidden via `desktop/test/hidden.cjs`.
- **CLI & shell:** Data goes to stdout, errors/progress to stderr; read commands support `--json`; failure/empty messages end with `Next:`. Shell commands in docs and replies must work in `zsh` (quote globs/brackets; never put `<placeholder>` templates inside runnable code blocks).
- **UI & product craft:** Follow [docs/design.md](docs/design.md). Omit missing values instead of showing fake zeros or `"not reported"`. Cut taglines, helper text, and secondary labels—if a screen needs them to make sense, fix the layout.
- **North star:** Make the best decision that elevates user experience (UX), developer experience (DX), and agent experience (AX) together without breaking anything.
- **Reporting:** End with what changed, which checks ran and their exact results, and any open questions. Never claim a check you did not run.

## Layout and Naming

- **`src/hearth/workbench/`:** `snake_case.py`, one focused module per capability (`sessions.py`, `projects.py`, `notes.py`, `skills.py`, `usage.py`, `transcript.py`).
- **`src/hearth/web_assets/`:** lowercase single-word or `kebab-case` files, one JS file per primary surface (`sessions.js`, `notes.js`, `skills.js`, `shell.js`) plus shared `dashboard.html` and `dashboard.css`.
- **`desktop/src/` and `desktop/test/`:** lowercase single-word or `kebab-case` TypeScript (`main.ts`, `backend.ts`, `guard.ts`, `runtime.ts`, `tray.ts`); tests named `<topic>.test.ts`.
- **`docs/`:** lowercase `kebab-case.md` living references only (`design.md`, `providers.md`, `commands.md`, `release.md`). Keep scratch notes, plans, and archives in `~/Hearth/`, never inside the repo.
- **Branches:** `<type>/<short-kebab-name>` (`feat/`, `fix/`, `chore/`, `docs/`), one active branch per agent, deleted after merge.

## Living References

- [docs/design.md](docs/design.md) — Fire-theme color tokens, typography, ember motion, and layout rules (amendable).
- [docs/providers.md](docs/providers.md) — Verified `claude`, `codex`, and `agy` CLI flags, modes, and quirks.
- [docs/commands.md](docs/commands.md) — CLI command reference (verified by `tests/test_cli.py`).
- [docs/release.md](docs/release.md) — Packaging and release checklist.
- [docs/agents/review.md](docs/agents/review.md) — Reviewer prompt read by `tasks.py` (temporary until Phase 2 removes the task pipeline).
