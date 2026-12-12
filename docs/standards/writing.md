# Writing standards

- **DOC-1** Write one sentence per line in Markdown.
  Why: a diff then shows exactly which sentence changed. Check: review. Origin: existing documentation.
- **DOC-2** Record each material, durable decision in an ADR; it stays proposed until the person approves it, and a changed decision gets a new ADR that supersedes the old one instead of editing it.
  Why: the reasoning behind every boundary stays readable after it changes. Check: review. Origin: ADR-0001.
  Retired: on 2026-12-12 replaced by the lightweight rule in `ARCHITECTURE.md` and `docs/providers.md`; old ADRs are archived in `docs/archive/decisions/`.
- **DOC-3** Before documenting a flag, option, or behavior of an external tool, confirm it against the installed version with `--help` or a run.
  Why: on 2026-09-26 the workbench specification listed `claude --max-turns` from memory, and `claude --help` for version 2.1.220 does not show it. Check: review. Origin: mistake, 2026-09-26.
- **DOC-4** Compute counts and figures from their source instead of estimating them.
  Why: on 2026-09-26 the specification said 17 accepted ADRs still hold, and counting the index gave 15. Check: review. Origin: mistake, 2026-09-26.
- **DOC-5** Mark a claim that comes only from a secondary source as unverified, and link the primary source when one exists.
  Why: Jev's sign-up credit appeared only on third-party sites, while TypeSafe's own pages stated only the price. Check: review. Origin: decision, 2026-09-26.
- **DOC-6** Shell commands in docs, scripts, and replies must run in zsh: quote globs, brackets, and words that start with `=`, and do not rely on word splitting of unquoted variables.
  Why: on 2026-09-26 unquoted `*` patterns and `for f in $missing` failed four times, and on 2026-09-27 `tmux -t =hearth-hearth` failed because zsh expands a leading `=` as a command path. Check: review, and run each documented command once in zsh. Origin: mistake, 2026-09-26.
- **DOC-7** A runnable command block contains only commands that work as written; show templates with placeholders as plain text or inside a sentence, never in a `bash` block.
  Why: on 2026-09-28 the person ran a `hearth task escape <id> "<what was missed>"` template from a bash block, and zsh read `<id>` as a redirection from a file named `id`. Check: review every bash block for `<` placeholders before sending it. Origin: mistake, 2026-09-28.

- **DOC-8** Before attributing a mechanism or requirement to another ADR, read its Decision section and any accepted amendments, check its status, and describe its actual permissions, restrictions, and limits.
  Why: on 2026-10-06 a draft of ADR-0036 called an excerpt scan "ADR-0029's match check" and let the person confirm quoted excerpts "as ADR-0032 requires", when ADR-0029 is a scope-coverage rule that says matching cannot catch paraphrases and ADR-0032 forbids overriding an exact-copy refusal. Check: review, because a mechanical citation check cannot establish that the interpretation is correct. Origin: mistake, 2026-10-06.
- **DOC-9** READMEs and user-facing docs use plain words; never use an ADR number, slice name, or standard ID without saying what it means.
  Why (inferred, not yet confirmed by the keeper): the keeper reads these to decide things, not to decode them. Check: review. Origin: corrections, 2026-10-29 ("don't overfill it with jargon, make it concise") and 2026-11-17 ("Please clarify in simple words").
- **DOC-10** Before calling a test run slow or hung on the keeper's Mac, compare its start and end or last-observed timestamps with `pmset -g log`, and use an awake rerun or mark the timing inconclusive if sleep overlapped the run or the timestamps cannot establish whether it did.
  Why: on 2026-12-09, apparent test delays of 31 and 16 minutes overlapped Mac sleep, and awake reruns finished in 37 and 11 seconds.
  Check: review.
  Origin: mistake, 2026-12-09, PR #134.
