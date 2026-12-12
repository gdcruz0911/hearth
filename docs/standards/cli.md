# CLI standards

Every `hearth` command follows these so that the person, agents, routines, and the command center can all use it.
They follow the [Command Line Interface Guidelines](https://clig.dev/).

- **CLI-1** Data goes to standard output; errors, warnings, and progress go to standard error.
  Why: anything reading the output, such as a `--json` consumer, a shell pipe, or an agent, receives only data. Check: review. Origin: decision, 2026-09-26.
  Known gap: failures raised as exceptions already reach standard error through `parser.error`, but `Next:` guidance for empty or missing results still prints to standard output.
- **CLI-2** Exit with 0 only when the command did what was asked, with 1 when it did not, and with 2 for invalid usage, which `argparse` already does.
  Why: scripts, agents, launchd, and the task loop decide what happened from the exit code alone. Check: review. Origin: decision, 2026-09-26.
  Known gaps: `remove` exits 0 when no document matched (`src/hearth/cli.py:185`), while `inspect` exits 1 in the same situation; failures reported through `parser.error` exit with 2, the invalid-usage code.
- **CLI-3** Every command that reads state accepts `--json` and then prints exactly one JSON value.
  Why: agents and the command center need a stable contract, while human-readable text changes as it is polished. Check: a test per command parses its `--json` output. Origin: decision, 2026-09-26.
- **CLI-4** Human output is plain aligned text that reads correctly without color; any color appears only when standard output is a terminal and `NO_COLOR` is unset.
  Why: color codes turn into garbage in logs, pipes, agent context, CI output, and Telegram messages. Check: review. Origin: decision, 2026-09-26.
- **CLI-5** Status words are the ones in `task.json`, `queued`, `running`, `waiting`, `done`, `failed`, and `cancelled`, spelled the same in the CLI, the command center, and notifications.
  Why: one vocabulary lets `grep` work everywhere and needs no translation between names. Check: review. Origin: decision, 2026-09-26.
- **CLI-6** A message about a failure or an empty result ends with `Next:` and the command to run.
  Why: the person or an agent can recover without reading documentation. Check: review. Origin: existing CLI guidance, commit fc2b243.
- **CLI-7** Never prompt for input when standard input is not a terminal; fail with the flag that answers the question instead.
  Why: routines and agents cannot answer a prompt, so the command would wait until its timeout. Check: review. Origin: decision, 2026-09-26.
- **CLI-8** A command that changes files, records, or indexes has a preview form and a separate apply form, unless an ADR grants a standing permission.
  Why: the Analog principle; ADR-0023 lists the standing permissions. Check: review. Origin: ADR-0015 and ADR-0016.
