# Hearth Architecture Decision Records

This index is maintained manually whenever an Architecture Decision Record is created or its status changes.
Each record is a standalone Markdown file with graph-indexable frontmatter.

| ID | Title | Status | Date | Superseded by | Amended by |
| --- | --- | --- | --- | --- | --- |
| [ADR-0001](ADR-0001-decision-record-governance.md) | Decision record governance | superseded | 2026-07-27 | ADR-0031 | - |
| [ADR-0002](ADR-0002-authoritative-provenance-store.md) | Authoritative provenance store | accepted | 2026-07-27 | - | - |
| [ADR-0003](ADR-0003-local-pdf-and-ocr-ingestion.md) | Local PDF and OCR ingestion | accepted | 2026-07-27 | - | - |
| [ADR-0004](ADR-0004-local-retrieval-and-index-lifecycle.md) | Local retrieval and index lifecycle | accepted | 2026-07-27 | - | - |
| [ADR-0005](ADR-0005-local-inference-runtime-and-hardware-profile.md) | Local inference runtime and hardware profile | accepted | 2026-07-27 | - | - |
| [ADR-0006](ADR-0006-evidence-bound-answer-contract.md) | Evidence-bound answer contract | accepted | 2026-07-27 | - | - |
| [ADR-0007](ADR-0007-structured-local-generator-response.md) | Structured local generator response | superseded | 2026-07-27 | [ADR-0021](ADR-0021-evidence-only-answers.md) | - |
| [ADR-0008](ADR-0008-local-embedding-and-flat-vector-index.md) | Local embedding and flat vector index | accepted | 2026-07-27 | - | - |
| [ADR-0009](ADR-0009-lexical-evidence-sufficiency-gate.md) | Lexical evidence sufficiency gate | accepted | 2026-07-29 | - | - |
| [ADR-0010](ADR-0010-verbatim-evidence-answer-contract.md) | Verbatim evidence answer contract | superseded | 2026-07-29 | [ADR-0021](ADR-0021-evidence-only-answers.md) | - |
| [ADR-0011](ADR-0011-transient-ocr-artifact-lifecycle.md) | Transient OCR artifact lifecycle | accepted | 2026-07-29 | - | - |
| [ADR-0012](ADR-0012-explicit-local-file-organization.md) | Explicit local file organization | superseded | 2026-07-30 | ADR-0027 | - |
| [ADR-0013](ADR-0013-source-freshness-attention.md) | Source freshness attention | superseded | 2026-07-30 | ADR-0026 | - |
| [ADR-0014](ADR-0014-explicit-source-relink.md) | Explicit source relink | superseded | 2026-07-30 | ADR-0027 | - |
| [ADR-0015](ADR-0015-loopback-local-web-interface.md) | Loopback local web interface | accepted | 2026-07-30 | - | ADR-0037 |
| [ADR-0016](ADR-0016-explicit-connected-source-roots.md) | Explicit connected source roots | superseded | 2026-07-30 | ADR-0026 | - |
| [ADR-0017](ADR-0017-numpy-and-chunk-level-relationships.md) | NumPy dependency and chunk-level document relationships | accepted | 2026-09-21 | - | - |
| [ADR-0018](ADR-0018-structure-aware-chunking-and-migration.md) | Structure-aware chunking and chunk version migration | accepted | 2026-09-21 | - | - |
| [ADR-0019](ADR-0019-semantic-retrieval-as-default.md) | Semantic retrieval as the default path | accepted | 2026-09-21 | - | ADR-0028 |
| [ADR-0020](ADR-0020-model-provisioning-network-boundary.md) | Model provisioning network boundary | superseded | 2026-09-21 | [ADR-0024](ADR-0024-outbound-data-policy.md) | - |
| [ADR-0021](ADR-0021-evidence-only-answers.md) | Evidence-only answers | superseded | 2026-09-23 | [ADR-0022](ADR-0022-workbench-boundary.md) | - |
| [ADR-0022](ADR-0022-workbench-boundary.md) | Workbench boundary | accepted | 2026-09-26 | - | ADR-0030, ADR-0035, ADR-0041 |
| [ADR-0023](ADR-0023-agent-execution-and-the-analog-principle.md) | Agent execution and the Analog principle | accepted | 2026-09-26 | - | ADR-0034 |
| [ADR-0024](ADR-0024-outbound-data-policy.md) | Outbound data policy | accepted | 2026-09-26 | - | ADR-0030, ADR-0035 |
| [ADR-0025](ADR-0025-official-clis-as-agent-runtime.md) | Official command-line tools as the agent runtime | accepted | 2026-09-26 | - | ADR-0041, ADR-0045 |
| [ADR-0026](ADR-0026-scheduled-vault-refresh.md) | Scheduled vault refresh | accepted | 2026-09-26 | - | - |
| [ADR-0027](ADR-0027-remove-file-organization-and-relink.md) | Remove file organization and relink | accepted | 2026-09-26 | - | - |
| [ADR-0028](ADR-0028-hybrid-retrieval-with-bm25-and-rrf.md) | Hybrid retrieval with BM25 and reciprocal rank fusion | accepted | 2026-09-28 | - | - |
| [ADR-0029](ADR-0029-cross-provider-handling-of-recalled-task-output.md) | Cross-provider handling of recalled task output | accepted | 2026-09-29 | - | - |
| [ADR-0030](ADR-0030-remove-telegram-as-a-destination.md) | Remove Telegram as a destination | accepted | 2026-09-29 | - | - |
| [ADR-0031](ADR-0031-decision-record-governance-with-amendments.md) | Decision record governance with amendments | accepted | 2026-09-29 | - | - |
| [ADR-0032](ADR-0032-approval-of-outbound-material-from-recall-tasks.md) | Approval of outbound material from recall tasks | accepted | 2026-09-30 | - | - |
| [ADR-0033](ADR-0033-supervisor-actions-and-the-restricted-operator-interface.md) | Supervisor actions and the restricted operator interface | accepted | 2026-09-30 | - | ADR-0037 |
| [ADR-0034](ADR-0034-supervisor-dispatch-through-the-operator-interface.md) | Supervisor dispatch through the operator interface | accepted | 2026-09-30 | - | - |
| [ADR-0035](ADR-0035-google-calendar-alerts-and-read-only-mail-for-the-morning-brief.md) | Google Calendar alerts and read-only mail for the morning brief | accepted | 2026-10-06 | - | - |
| [ADR-0036](ADR-0036-agent-written-vault-notes-with-attribution.md) | Agent-written vault notes with attribution | accepted | 2026-10-06 | - | - |
| [ADR-0037](ADR-0037-dashboard-sessions-and-scoped-actions.md) | Dashboard sessions and scoped actions | accepted | 2026-10-07 | - | ADR-0038, ADR-0041 |
| [ADR-0038](ADR-0038-desktop-app-launch-sessions-and-lifecycle.md) | Desktop app launch, sessions, and lifecycle | accepted | 2026-10-08 | - | ADR-0040, ADR-0041 |
| [ADR-0039](ADR-0039-roles-and-models-chosen-by-the-person.md) | Roles, models, and the supervisor conversation, chosen by the person | accepted | 2026-10-09 | - | - |
| [ADR-0040](ADR-0040-update-stops-the-backend-before-taking-the-maintenance-lock.md) | An update stops the backend before it takes the maintenance lock | accepted | 2026-10-09 | - | - |
| [ADR-0041](ADR-0041-conversation-and-session-workbench.md) | Conversation and session workbench | accepted | 2026-10-12 | - | ADR-0044, ADR-0045 |
| [ADR-0042](ADR-0042-keeper-settings-and-scoped-handoff.md) | Keeper settings and scoped handoff | proposed | 2026-10-13 | - | - |
| [ADR-0043](ADR-0043-scoped-supervisor-evidence.md) | Scoped supervisor evidence | proposed | 2026-10-13 | - | - |
| [ADR-0044](ADR-0044-session-drafts-and-opening-the-work-folder.md) | Session drafts and opening the work folder without a preview | accepted | 2026-10-17 | - | - |
| [ADR-0045](ADR-0045-claude-conversation-approvals.md) | Approving or denying a Claude conversation's commands | accepted | 2026-10-20 | - | ADR-0046, ADR-0048 |
| [ADR-0046](ADR-0046-git-access-and-trusted-checks-for-approved-claude-commands.md) | Git access and trusted checks for approved Claude commands | accepted | 2026-10-21 | - | - |
| [ADR-0047](ADR-0047-checks-for-codex-conversations.md) | Checks for Codex conversations | accepted | 2026-10-23 | - | - |
| [ADR-0048](ADR-0048-owning-a-crashed-turns-shell-by-record.md) | Owning a crashed turn's shell by record, not by marker | accepted | 2026-10-28 | - | - |

Current product priorities are in [PRODUCT.md](../../PRODUCT.md) and [workbench-next-plan.md](../workbench-next-plan.md).
ADR-0041 covers the direct-session scope needed by slices 1 and 2.
ADR-0042 holds slice 3 settings and handoff authority, and ADR-0043 holds slice 4 supervisor evidence authority.
The keeper accepted ADR-0041 on 2026-10-13. ADR-0042 and ADR-0043 have the keeper's support recorded but remain proposed, to be revisited before slices 3 and 4; neither changes an accepted record until approved under ADR-0031.

## Visual review

The local [ADR decision desk](../../prototypes/adr-review/index.html) compares current and proposed behavior, tradeoffs, boundaries, and required evidence for each scope.
It includes full source snapshots and collects Support, Needs revision, Defer, or Reject choices with notes.
Copy or export a review to discuss it in the chat; the page sends nothing automatically and changes no formal ADR status.
The [prototype guide](../../prototypes/adr-review/README.md) explains how to refresh it for later proposals and restore exported reviews.
