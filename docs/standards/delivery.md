# Delivery standards

How a change travels from an idea to the Hearth you run.
The [delivery track](../workbench-plan.md#delivery-track) adds releases, images, and cluster rollouts as the phases that need them arrive.

- **DEL-1** Every change reaches `main` through a pull request whose `check` job passed; nothing is pushed to `main` directly.
  Why: `main` is what you run and what every agent branches from, so a broken `main` also breaks the next task. Check: the ruleset on `main`. Origin: decision, 2026-09-26.
- **DEL-2** Work happens on short-lived branches named `<type>/<short-name>` by people and `hearth/<task-id>` by the workbench, and a branch is deleted after it merges.
  Why: one branch per change keeps each review small and gives each worktree exactly one branch. Check: review. Origin: decision, 2026-09-26.
- **DEL-3** Pull request titles follow Conventional Commits, `type: summary` with `feat`, `fix`, `refactor`, `docs`, `test`, or `chore`, and pull requests are squash-merged so each becomes one commit on `main`.
  Why: all 33 commits before the workbench pivot already follow this, and squashing turns a branch's checkpoint commits into one reviewable change whose title can become a release note. Check: review. Origin: existing history.
- **DEL-4** CI runs exactly the check command in `AGENTS.md`, on the same Python version as the local environment.
  Why: a check that passes in one place and fails in the other teaches you to ignore one of them. Check: `.github/workflows/check.yml`. Origin: decision, 2026-09-26.
- **DEL-5** A change that alters behavior updates the documentation, standards, and ADRs that describe it in the same pull request.
  Why: agents read these files as instructions; on 2026-09-26 a cleanup found generator-era documentation still describing code that ADR-0021 had removed three days earlier. Check: review. Origin: mistake, 2026-09-26.
- **DEL-6** Before untracking files that another branch still tracks, copy them outside the repository or merge the untracking first.
  Why: on 2026-09-26 a squash merge switched to an old `main` that still tracked the local docs, and Git deleted 29 of them from disk because it treats ignored files as disposable. Check: review before any change to `.gitignore` that untracks files. Origin: mistake, 2026-09-26.
- **DEL-7** Hearth-opened pull requests use a Conventional Commit title the implementer proposes on a `PR title:` line, checked by Hearth, with a flagged `chore:` fallback; a body with four short sections in this order: Why (the goal), What changed (the implementer's `PR summary:` line and the changed files), Risk (the approving reviewer's risk and what the verifier could not check), and Checks (check and guards, verification, review, and CI), then which agents built it, plus `Closes #N` when the task came from an issue; and no local paths, receipts, prompts, vault excerpts, or attribution.
  They open as drafts, become ready only after CI passes, are updated rather than duplicated when a task reruns, and are merged only by the person.
  Why: the title becomes the squash commit on `main`, every Hearth pull request repeats whatever convention it follows, and the person and later agents read these descriptions to maintain the code; the order was set by the person on 2026-09-28. Check: a test builds a Hearth pull request's title and body and checks them against this rule. Origin: decision, 2026-09-28.
- **DEL-8** Stage files by explicit path, inspect the staged diff before committing, and never use `git commit -a`.
  Why: on 2026-10-18 a diagnostics-only commit made with `git commit -am` swept the keeper's unrelated uncommitted README and package metadata drafts into a branch pushed to the public repository. Check: `git diff --cached --stat` before every commit. Origin: mistake, 2026-10-18.
