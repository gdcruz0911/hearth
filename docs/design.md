# Hearth Design Foundation

This is Hearth's living visual baseline—enforced so the app stays cohesive today, and meant to evolve cleanly as new ideas land.

## Color Tokens

Use these CSS variables for semantic meaning and no ad-hoc colors; every normal text token maintains at least 4.5:1 contrast on `--bg`, `--panel`, `--soft`, and `--hover` in both themes.

| Token | Dark | Light | Meaning |
| --- | --- | --- | --- |
| `--bg` | `#171310` | `#f6f3ed` | Page background |
| `--side` | `#171310` | `#f6f3ed` | Sidebar |
| `--panel` | `#1e1a16` | `#fdfcf9` | Cards and panes |
| `--soft` | `#28231f` | `#eeebe5` | Quiet fills: your message, find input, inline code |
| `--hover` | `#322d28` | `#e7e3db` | Hover and selection |
| `--line` | `#36302b` | `#dedad3` | Borders |
| `--text` | `#e8e4dc` | `#302a22` | Body text |
| `--muted` | `#a39e93` | `#665f56` | Secondary text, not run, cancelled |
| `--ember` | `#ff9a1f` | `#9a4a00` | Accent, primary controls, running agent |
| `--attention` | `#ffcf5c` | `#7a5b00` | Waiting for the person |
| `--ok` | `#82be96` | `#295c3d` | Passed, done, verified |
| `--stale` | `#98b4ee` | `#3b5592` | Stale or out-of-date state |
| `--failed` | `#f4928a` | `#9a3130` | Failed, refused, error |
| `--flame-core` | `#ffc94d` | `#c27a00` | Fire effects only (never text) |
| `--flame-deep` | `#e8461c` | `#b23a12` | Fire effects only (never text) |

## Theme and Typography

- Dark is the default; light follows `prefers-color-scheme` or the keeper's toggle using the table above.
- Use the system UI font stack and a monospace stack for commands, paths, IDs, and transcripts.
- Never load external web fonts, images, or scripts from another host.

## Motion

- Ambient motion belongs to running work only: a running agent pulses softly in `--ember`/`--flame-core`, and the composer's hearth edge breathes while active (no sparks anywhere else).
- Waiting approvals hold a steady `--attention` gold line docked on top of the composer without moving; stopped is ash; failed is `--failed`.
- Interactive feedback (press, hover, focus, view crossfades, sliding drawers) stays quick (under 250 ms, strong ease-out, faster exits than entrances).
- Honor `prefers-reduced-motion` by stopping all ambient animation and falling back to simple crossfades.

## Layout and Interaction Principles

- **Composer-first:** Starting work means typing directly in a conversation's message box where project, access mode, provider, model, and effort live—never add extra setup forms that Claude Code, Codex, or T3 Code do not need.
- **Responsive desktop shell:** Below 1180 px wide, the right inspector becomes a drawer that starts closed; below 900 px, the sidebar does too. No phone layout.
- **Honest empty states:** Leave out missing values rather than drawing `0%`, `"not reported"`, or placeholder labels.
- **Minimal copy:** Cut taglines, helper text, and secondary labels—fix the layout when a control is unclear.
