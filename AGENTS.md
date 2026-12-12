# Agent instructions

Codex reads this file directly, Claude Code reads it through `CLAUDE.md`, and the Antigravity CLI (`agy`) reads it directly.

- Set up with `python3 -m venv .venv` and `.venv/bin/python -m pip install -e .`.
- Check every change with `PYTHONPATH=src .venv/bin/python -m unittest discover -s tests`.
- Read [the coding requirements](CODING_REQUIREMENTS.md) before changing anything, then only the topic files your change touches.
- Use the domain words in [CONTEXT.md](CONTEXT.md); trust boundaries live in [ARCHITECTURE.md](ARCHITECTURE.md) (historical ADRs are archived in [docs/archive/decisions](docs/archive/decisions/README.md)), and CLI behavior notes live in [docs/providers.md](docs/providers.md).
- When Hearth starts you as a reviewer, follow the reviewer guide in your prompt; [docs/agents/review.md](docs/agents/review.md) is its source, and Hearth sends the copy from the task's base commit.
- You may commit and push to your own fix branch and open a pull request without asking; staging follows DEL-8, and merges, tags, installs and branch deletion stay with the person.
- End with what changed, which checks ran and their results, and any open questions.
- Report outcomes faithfully: if something failed or you could not check it, say so plainly, and never claim a check you did not run.
- Cut taglines, helper text and secondary labels. If a screen needs them to make sense, fix the layout.
- Make the best decision that will elevate all three: the user experience (UX), developer experience (DX), and agent experience (AX) always, without breaking anything.
