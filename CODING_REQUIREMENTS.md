# Coding requirements

This is the hub for the standards every change in this repository must meet.
`AGENTS.md` sends every agent here.
Read this page, then only the topic files your change touches, the same way a skill's description is always visible and its body is read only when relevant.

## Topics

| File | Read when | Prefix |
| --- | --- | --- |
| [cli.md](docs/standards/cli.md) | Adding or changing a command, its output, or its errors | CLI |
| [code.md](docs/standards/code.md) | Writing or changing Python | CODE |
| [testing.md](docs/standards/testing.md) | Adding or changing tests, fixtures, or evaluations | TEST |
| [delivery.md](docs/standards/delivery.md) | Branching, committing, opening a pull request, changing CI, or releasing | DEL |
| [writing.md](docs/standards/writing.md) | Writing documentation, ADRs, specifications, or any factual claim | DOC |
| [design.md](docs/standards/design.md) | Changing anything visual | UI |

- **UI-1** Until `design.md` exists, reuse the existing styles in `src/hearth/web_assets/app.css` and do not invent a new visual style; ask the person instead.
  Why: the visual design is decided in Phase 11 against real data, and styles invented earlier get redone. Origin: decision, 2026-09-26.
  Retired: on 2026-10-05 `design.md` was written from the selected prototype, and its UI standards apply instead.

Core trust boundaries live in [ARCHITECTURE.md](ARCHITECTURE.md), provider CLI notes in [docs/providers.md](docs/providers.md), historical ADRs in [docs/archive/decisions](docs/archive/decisions/README.md), and domain words in [CONTEXT.md](CONTEXT.md).
An invariant in `ARCHITECTURE.md` outranks a standard; a conflict between them is a finding to raise, not a choice to make.

## How a standard reads

```text
- **CLI-2** The rule, in one sentence.
  Why: the failure it prevents. Check: the test or guard that enforces it, or "review". Origin: date and source.
```

IDs are never reused.
A retired standard stays, marked `Retired:` with its reason, so earlier review findings that cite it still resolve.

## How standards grow

Standards come from real mistakes and explicit decisions, never from speculation.

1. When a mistake is found, whether by a failed check, a review finding, an escape, or a correction in conversation, first ask whether a test or guard can catch it next time.
   If one can, write that: a check that runs beats a sentence that has to be remembered.
2. Otherwise add a standard to the matching topic file, or sharpen an existing one, with its why, check, and origin.
3. If no topic fits, add a topic file under `docs/standards/` and a row above; a topic file is created only when it has a standard to hold.
4. Agents may propose a standard in a report or a retro run, and the person approves it, like any promotion.
5. Reviewers cite standard IDs in their findings; a finding that matches no standard is a candidate for a new one.
6. When a test starts enforcing a standard, its `Check:` names that test.
