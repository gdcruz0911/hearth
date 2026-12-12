# Design standards

Direction update, 2026-10-12: [PRODUCT.md](../../PRODUCT.md) and [workbench-ui.md](../workbench-ui.md) propose a conversation work area with direct agent sessions as the primary experience.
[ADR-0041](../decisions/ADR-0041-conversation-and-session-workbench.md), accepted 2026-10-13, replaces UI-6's Hub-first hierarchy and adds the required interactions; since v0.4.0 the app opens on Sessions.
The existing visual tokens, typography, status meanings, and motion rules remain the foundation of the new UI.

Hearth's interface follows the prototype the keeper selected, `prototypes/workspace/revisions/r1-selected-direction.html`, for its structure and dark base, MonoCode's session layout for how agents are shown, and Hearth's own theme: a hearth that someone tends and a steady heartbeat.
The prototype sets direction, not every workflow detail.
From the redesign on branch `feat/workbench-redesign` (2026-10-27), the shell's composition and warm surfaces follow `prototypes/workbench-overhaul` instead (UI-10); status meanings and motion rules are unchanged.

- **UI-2** Use these colors as CSS variables and no others for meaning; normal text in each color reaches at least 4.5:1 on its background and panels.

  | Token | Dark | Light | Meaning |
  | --- | --- | --- | --- |
  | `--bg` | `#171310` | `#f6f3ed` | Page |
  | `--side` | `#171310` | `#f6f3ed` | Sidebar |
  | `--panel` | `#1e1a16` | `#fdfcf9` | Cards and panes |
  | `--soft` | `#28231f` | `#eeebe5` | Quiet fills: your message, the find field, inline code |
  | `--hover` | `#322d28` | `#e7e3db` | Hover and selection |
  | `--line` | `#36302b` | `#dedad3` | Borders |
  | `--text` | `#e8e4dc` | `#302a22` | Body text |
  | `--muted` | `#a39e93` | `#665f56` | Secondary text, not run, cancelled |
  | `--ember` | `#ff9a1f` | `#9a4a00` | Accent, primary controls, and a running agent |
  | `--attention` | `#ffcf5c` | `#7a5b00` | Waiting for the person |
  | `--ok` | `#82be96` | `#295c3d` | Passed, done, verified |
  | `--stale` | `#98b4ee` | `#3b5592` | Freshness other than `current` |
  | `--failed` | `#f4928a` | `#9a3130` | Failed, refused, error |
  | `--flame-core` | `#ffc94d` | `#c27a00` | Fire effects only, never text: the gold core of embers and the message box glow |
  | `--flame-deep` | `#e8461c` | `#b23a12` | Fire effects only, never text: the red tip of the glow line |

  Why: one meaning per color keeps status readable at a glance, and the warm accent carries the hearth theme. Check: review, and the contrast values computed on 2026-10-05 and recomputed on 2026-10-27 and 2026-12-08. Origin: decision, 2026-10-05.
  Values changed 2026-10-27 on branch `feat/workbench-redesign`: the warm surfaces of the selected `prototypes/workbench-overhaul` prototype, converted from its OKLCH values; names and meanings are unchanged, and every text color still reaches 4.5:1 on `--bg`, `--panel`, `--soft`, and `--hover` in both themes (lowest: light `--muted` on `--hover`, 4.92:1).
  ADR-0041 says the existing visual tokens remain; on 2026-10-28 the keeper said they are not tied to the earlier values and want the workbench as close to the selected prototype as possible, so the names and meanings are what remain.
  Values changed 2026-12-08 on branch `feat/fire-theme` (PR #130), the keeper's choice after studying Antigravity's themed message box: the accent moved from peach to a flame amber, so it no longer sits close to Claude's terracotta.
  The keeper chose gold for "needs you" over keeping it blue; gold and the old olive `--stale` were then too alike, worst in the light theme, so on the keeper's yes `--stale` took the old blue.
  Knowledge nodes, recall links, and the knowledge map's neighborhood had used the old blue only as a hue, so they became neutral `--text-2` and gold keeps one meaning.
  Every text color still reaches 4.5:1 on `--bg`, `--panel`, `--soft`, and `--hover` in both themes (lowest: light `--ember` on `--hover`, 4.89:1).
- **UI-3** Dark is the default, light follows `prefers-color-scheme` or the person's toggle, and both use the table above.
  Why: the selected prototype is dark-first and shipped a light variant. Check: review. Origin: decision, 2026-10-05.
- **UI-4** Use the system font stack, and a monospace stack for commands, paths, IDs, and transcripts; load no web fonts, images, or scripts from another host.
  Why: the interface makes no outbound request (ADR-0015, ADR-0024). Check: the browser test that the page opens with no outbound request. Origin: decision, 2026-10-05.
- **UI-5** Ambient motion belongs to running work only: a running agent pulses like a heartbeat as a small ember (a `--flame-core` center in `--ember` with a soft glow), and the link feeding it carries a slow ember flow; nothing else moves on its own.
  The message box is the one hearth: while an agent works, the glow on its bottom edge breathes and thin wisps and sparks rise off its top corners; sparks appear nowhere else.
  While an approval waits, the box holds a steady gold line and the approval docks on top of it without moving; stopped is ash, and failed is a `--failed` line.
  Motion that answers the person is allowed and expected when it is quick: press feedback (scale 0.97), hover and focus, a view crossfade, a panel sliding from the side it belongs to, a task that just arrived or changed state, and the hub graph settling or carrying a dragged node's momentum; routine transitions stay under 250 ms with a strong ease-out, and exits run faster than entrances.
  With `prefers-reduced-motion`, ambient motion stops (no breathing, wisps, or sparks), movement becomes crossfades, and the graph settles without animating.
  Why: the keeper wants the app to feel alive, and motion that conveys state or answers input does that without becoming noise. Check: review. Origin: decisions, 2026-10-05 and 2026-10-06.
- **UI-6** The app is one shell with a sidebar: the hub is the home page, with a pinned "Needs you" overlay, and the task list, Knowledge, and agent sessions are tabs; tab order and the default tab are a setting.
  The hub is an interactive graph centered on Hearth, with projects, tasks colored by status, agents (runs), and knowledge folders and documents, linked by belonging, by semantic relationship, and by recall delivered to a task; clicking a task opens its detail, an agent its live session, and a document its sources.
  Node types and link kinds are rows in one table (data source, color token, size, click action), so adding or removing one is a row, not new logic; it starts with folders and the most-linked documents and expands on click.
  Why: the keeper wants to see how everything connects and to change what the hub shows without rework; MonoCode's sessions-as-tabs remain for watching agents. Check: review. Origin: decisions, 2026-09-27 and 2026-10-05.
- **UI-7** Keep retrieved, accepted by the evidence check, and independently verified visibly distinct, and label accepted evidence "not verified".
  Why: the three mean different things, and a dashboard that blurs them overstates what Hearth knows. Check: review. Origin: prototype r3, 2026-09-28.
- **UI-8** Leave out a missing value: never draw it as a number, a 0%, or a success, and never fill its place with a label such as "not reported"; show an unknown status value as itself.
  Why: absence of evidence is not evidence of success (CODE-7), and on 2026-10-29 the keeper rejected a "not tracked yet" placeholder in Pulse's menu bar: "that seems verbose for such small window space".
  Check: review. Origin: prototype contract, 2026-09-28; rewritten 2026-12-01 from that correction.
- **UI-9** Where the person would act and the dashboard cannot yet, show the exact command to run in the terminal instead of a control.
  Why: dashboard actions wait for their authorization test (ADR-0033). Check: review. Origin: decision, 2026-09-30.
- **UI-10** Accepted by the keeper on 2026-10-28: the workbench shell follows `prototypes/workbench-overhaul`: a titlebar with Find (⌘K) and the theme and inspector toggles; a sidebar with Conversations, Inbox (UI-6's "Needs you", renamed by the keeper on 2026-10-28), projects and their conversations, then Tasks, Knowledge, Hub, and Open on; one rounded panel for the current view; a work inspector (Activity, Changes, Details) beside Conversations and the Inbox; and a status bar for running work, what needs the keeper, and the backend connection.
  Below 1180 px wide the inspector becomes a drawer that starts closed; below 900 px the sidebar does too. No phone layout.
  Why: the keeper selected this composition on 2026-10-27, and a smaller desktop window must keep the conversation readable. Check: review. Origin: proposal from the redesign on branch `feat/workbench-redesign`, 2026-10-27; these docs describe that branch until it merges.
- **UI-11** Starting work means typing in a conversation's message box, where the model and effort are also chosen; before designing any Hearth flow, check how the Claude Code app, the Codex app, and T3 Code handle it, and never add steps they don't have.
  Why: "I simply wanted to have a place where I could use both at the same time instead of switching back and forth with the apps."
  Check: review. Origin: corrections, 2026-11-06 ("I think its too manual to start a task") and 2026-11-16 ("it doesn't feel quite usable like Claude Code App, Codex App, T3Code, or Orca").
