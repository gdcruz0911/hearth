# Hearth commands

Link the command once with `ln -s "$PWD/.venv/bin/hearth" ~/.local/bin/hearth` from the repository, then run `hearth` from anywhere; `hearth <command> --help` shows every option.
Hearth keeps its records and settings in `~/.hearth`; set `HEARTH_HOME` to an absolute path to use another folder, such as for a trial run, while agents keep the sign-ins under your real home.
`~/.hearth/models.json` sets an optional default model per provider.
A test in `tests/test_cli.py` fails when a command is missing from this table, so it stays in sync with the CLI parser.

| Command | What it does |
| --- | --- |
| `hearth import <path>` | Import one local Markdown or text note (`.md`, `.markdown`, `.txt`). |
| `hearth search "<question>"` | Answer from cited FTS5 BM25 evidence, or abstain. Add `--json` for one JSON value separating accepted evidence from retrieved candidates. |
| `hearth recall "<question>"` | For agents: search only the profile's `recall_roots` and print one JSON value like `search --json`, with the scope named; refuses when no recall roots are set. |
| `hearth list` | List imported documents and their IDs. Add `--json` for one JSON array of document metadata, never text or source paths. |
| `hearth inspect <id>` | Show one document's provenance metadata. Add `--json` for one JSON value. |
| `hearth health` | Summarize collection attention items and next actions. Add `--json` for one JSON value. |
| `hearth reindex <path>` | Re-extract one changed note. |
| `hearth remove <path>` | Remove a document's records; the source file stays. |
| `hearth profile create <path> --database <file>` | Create a private runtime profile, never over an existing one. `--database` must be an existing, current Hearth database, checked read-only and left unchanged; add `--create-database` to create a new, empty knowledge base where nothing exists yet. `<HEARTH_HOME>/profile.json` is every command's default profile. |
| `hearth usage` | Show five-hour and weekly plan use for Claude and Codex. With `--json`, each provider row includes `windows` (`label`, `used_percent`, `resets_at`, `sampled_at`). Unknown values are `null`, never 0. |
| `hearth usage statusline` | Record Claude's limits from its status line JSON. |
| `hearth tools` | Show where Hearth finds `git`, `claude`, `codex`, `agy`, and `gh`, with each version. Exits 1 when `git` or both `claude` and `codex` are missing; `--json` prints one object. |
| `hearth web` | Open the local web interface on this Mac only (Conversations, Inbox, Notes, and Skills views). The launch link works once. The desktop app runs `hearth web --desktop --handshake-fd <n>`, reading data only from `<HEARTH_HOME>/profile.json`. For local development, run `npm --prefix desktop run dev`. |
| `.venv/bin/python -m hearth.install runtime --base <python> --ref <tag>` | From the checkout, build a released pure-stdlib runtime under `~/Library/Application Support/Hearth/runtime/` from a committed git ref, verify its desktop handshake, and switch `current` to it. Pair with `desktop/package-app.sh` for milestone `Hearth.app` builds. |
