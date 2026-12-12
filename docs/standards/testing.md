# Testing standards

- **TEST-1** Write the test before the code for deterministic logic.
  Why: a failing test states the goal precisely, and passing tests are the finish condition agents are held to. Check: review. Origin: decision, 2026-09-26.
- **TEST-2** Tests never call a real provider, Jev, Telegram, or GitHub; they use `tests/fake_agent.py` and canned responses.
  Why: tests must be free, fast, and repeatable, and plan usage is the budget. Check: review. Origin: workbench specification.
- **TEST-3** Fixtures and evaluation corpora contain only synthetic or public data, under `tests/fixtures/public/`.
  Why: private documents must never reach version control. Check: `.gitignore` and review. Origin: `docs/privacy.md`.
- **TEST-4** A test that needs a local tool or model skips when it is absent, with `unittest.skipUnless`.
  Why: CI and fresh machines run the suite without Poppler, OCRmyPDF, or MLX. Check: CI passes on `ubuntu-latest`. Origin: existing integration tests.
- **TEST-5** Agent behavior, such as reviewing, verifying, routing, and recall, is measured with evaluation sets recorded in `docs/evaluation.md`, not with pass-or-fail tests.
  Why: model output varies between runs, so a single pass or failure says little. Check: review. Origin: workbench specification.
- **TEST-6** Code that launches an external CLI gets one real run of each new invocation before its pull request, not only a test of the command it builds.
  Why: on 2026-09-27 `hearth task new --interactive` passed its tests, but Claude never received the task, because `--allowedTools` takes several values and swallowed the prompt that followed it. Check: the pull request description names the real run. Origin: mistake, 2026-09-27.
- **TEST-7** Never change or skip a test unrelated to the goal to make a check pass; when the environment blocks a test, report it instead, such as under a verifier's `not_checked`.
  Why: on 2026-09-27 a fix run added `skipTest` to the unrelated web tests because a verifier's sandbox could not bind a loopback port, and the reviewer approved it. Check: the guards fail any added test skip unless the goal asks for one, and reviewers cite TEST-7 for other unrelated test changes. Origin: mistake, 2026-09-27.
- **TEST-8** Set `HEARTH_UNFOCUSED=1` in the environment passed to every Electron test launch, including second-instance launches, so test windows cannot take keyboard focus.
  Why: on 2026-12-09, Electron test windows received keystrokes the keeper intended for other apps.
  Check: `desktop/test/launch-guard.ts` checks use of the launch helpers before the desktop suite runs, and `desktop/test/launch.test.ts` checks that windows are visible and cannot take focus on macOS.
  Origin: mistake, 2026-12-09, PR #134.
