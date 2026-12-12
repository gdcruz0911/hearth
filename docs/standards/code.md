# Code standards

- **CODE-1** Code outside `src/hearth/workbench/`, except `src/hearth/cli.py`, never imports the workbench.
  Why: Hearth Knowledge keeps its local-only promise only if it cannot reach workbench code. Check: the import-boundary test planned for Phase 1. Origin: ADR-0022.
- **CODE-2** Use the standard library or an existing dependency first; a new dependency needs its reason stated in the change, and one that affects a boundary needs an ADR.
  Why: Hearth has one runtime dependency, and adding it was a recorded decision. Check: review of `pyproject.toml`. Origin: ADR-0017.
- **CODE-3** Parse external data defensively: any field in a provider log, command-line event, or API response may be missing or `null`.
  Why: on 2026-09-26 a script reading Codex session logs crashed on a `token_count` event whose `rate_limits` was `null`. Check: parser tests include missing and `null` fields. Origin: mistake, 2026-09-26.
- **CODE-4** Provider differences live in data, as argument tables and small extractors, not in class hierarchies.
  Why: only four results are normalized per run, and each provider's tool changes independently. Check: review. Origin: ADR-0025.
- **CODE-5** Treat Telegram messages, board messages, agent output, verifier claims, and connector content as untrusted input, and validate them where they enter.
  Why: each can be wrong or can carry instructions aimed at an agent. Check: tests for rejected senders, missing evidence, and malformed replies. Origin: decision, 2026-09-26.
- **CODE-6** Never write private data to the repository: documents, OCR output, databases, indexes, model weights, credentials, prompts, responses, or real local paths.
  Why: paths reveal user names and directory structure, and the rest is the person's private data. Check: `.gitignore` and review of `git status` before every commit. Origin: `docs/privacy.md`.
- **CODE-7** A success status needs positive evidence that the work happened, such as a change, a report, or a check that ran and passed, not only the absence of an error.
  Why: on 2026-09-27 an Antigravity run was refused its first command, changed nothing, and was recorded as done because its provider reported success and the unchanged code passed the check. Check: a test per status that a run with no evidence cannot reach it. Origin: mistake, 2026-09-27.
- **CODE-8** Never hardcode a list of agents, a model, a plan name, or a usage threshold; read them from the agent catalog or the source data and show whatever comes back, and let any project or conversation use any model.
  Why: "this is a multi-agent workbench that could potentially support more agents."
  Check: review. Origin: corrections, 2026-10-29 ("build as if hearth's agent catalog may expand", "tasks and projects shouldn't be locked to specific models", "this treshold feels a little bit hardcoded").
