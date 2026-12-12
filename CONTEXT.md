# Hearth

Hearth is one person's personal agentic organ and workbench.
It brings conversations, CLI agents, models, projects, knowledge, and bounded routines into one persistent place to work.
Hearth Knowledge indexes sources in place and supplies evidence with provenance; it is the memory foundation of the workbench.
[PRODUCT.md](PRODUCT.md) defines the intended product, and [the UI specification](docs/workbench-ui.md) defines proposed interactions.
These describe direction, not completed implementation; accepted ADRs still govern execution.

## Workbench language

**Keeper**:
The person Hearth serves and the owner of its work, settings, and accepted memory.

**Workspace**:
The keeper's visible working context, linking conversations, sessions, tasks, and results.
A project workspace refers to a configured repository; a proposed personal workspace supports research and planning without requiring a repository.
It is distinct from a knowledge Collection and from a writable checkout.

**Conversation**:
A durable exchange with the keeper, including messages and links to work started from them.
It may use a direct agent or a supervisor; it is not itself permission to dispatch workers.

**Session**:
The continuity of one agent's interaction through a particular CLI and recorded context.
Resuming a session uses that CLI's supported mechanism; changing CLI creates a new session with an explicit handoff.

**CLI**:
The installed command-line tool that executes an agent and owns its sign-in and supported capabilities.

**Provider**:
The service or plan a CLI run uses and the destination governed by Hearth's disclosure policy.
It is distinct from the selected model and the role assigned to the agent.

**Model**:
The model requested for a run, with the actual model reported separately when the CLI supplies it.

**Role**:
A job assigned to an agent, such as implement, test, verify, review, retro, or supervisor.
It does not imply a required model family.

**Task**:
Bounded delegated work with a goal, permissions, status, runs, and reviewable results.
Coding tasks have their own worktrees; the proposed direct conversation need not create a task for every message.

**Run**:
One invocation of an agent, with its prompt, CLI, provider, requested and reported model, limits, events, and outcome recorded.

**Artifact**:
A result of work, such as a diff, report, diagram, or generated file, linked to its task or session and producing run.
An artifact is not automatically accepted memory or verified evidence.

**Handoff**:
An explicit transfer of selected context or results to another session, with its origin and destination scope recorded.
It does not transfer a provider's internal session state.

**Routine**:
Bounded work on a schedule the keeper enabled, with visible limits and results.

**Memory**:
Keeper-approved knowledge used across work, distinct from unaccepted agent output and execution history.

## Governing principle

**Analog**:
Hearth never changes what you own without you: your sources, your base branches, your memory, or your settings.
Agents may work unattended, but only inside their own checkout or container, within limits you set in advance.
What they produce waits for you to review, merge, or promote.
Scheduled routines start, do bounded work, and exit; there is no always-on process.
When something goes wrong or needs a decision, Hearth records it, tells you, and waits.
_Avoid_: Autonomous, smart, seamless, background sync.

## Language

### Files and records

**Source**:
An original file on disk that a person chose to connect. Hearth reads it and never moves,
copies, rewrites, or deletes it.
_Avoid_: Upload, attachment, asset.

**Document**:
Hearth's record of one Source — its pages, chunks, and provenance. Distinct from the
Source itself: removing a Document deletes the record, never the file.
_Avoid_: File, item, entry.

**Collection**:
Every Document in one database. The full extent of what Hearth can answer from.
_Avoid_: Library, corpus, workspace, vault.

**Source root**:
A folder a person has explicitly connected, making its supported files eligible for
review. Connecting a root grants permission to scan, not to import.
_Avoid_: Watched folder, scanned directory.

**Profile**:
A saved set of runtime paths — database, models, index, source roots — so a person need
not retype them. Configuration only; it holds no documents.

### Provenance

**Page**:
One unit of a Source as its extractor found it. A note is one page; a PDF has the pages it
has. Pages are never merged.

**Chunk**:
A contiguous span of one Page's text, stored with its character offsets. The smallest unit
Hearth retrieves, and an internal artifact — a person never asks for a chunk by name.
_Avoid_: Passage, segment, node.

**Provenance**:
The unbroken chain Document → Page → Chunk → Citation. Every claim Hearth makes must be
traceable back along it. This chain is the asset; everything else is replaceable.

**Extraction method**:
How a Page's text was obtained — native, or OCR. Carried through to Citation, because
OCR text deserves less trust and the reader should see that.

### Answering

**Evidence**:
A Chunk paired with a relevance score, retrieved for one question and not yet shown to
anyone. The input to answering.

**Citation**:
The rendered provenance of a Chunk that supported an answer — source, page, section,
quote, extraction method. What the person actually sees.
_Avoid_: Reference, footnote, link.

**Abstention**:
Hearth's refusal to answer when no retrieved Evidence supports one. A first-class,
correct outcome — never a failure or an empty state.
_Avoid_: No results, not found, error.

### Relationships

**Semantic index**:
Derived vectors for every Chunk in a Collection, stored in a versioned local directory.
Always rebuildable from Sources and provenance; never authoritative.
_Avoid_: Vector database, embeddings store.

**Relationship**:
A link between two Documents, carrying the specific cross-document Chunk pair that
explains it. An edge without its explaining pair is not a Relationship.
_Avoid_: Similarity, match, connection.

**Neighborhood**:
A cluster of Documents connected by Relationships. What the map draws.
_Avoid_: Cluster, group, topic.

**Map**:
The visual graph of Documents and their Relationships. An overview of evidence-backed
structure, not a picture of every file.
_Avoid_: Graph view, canvas.

### Attention

**Attention**:
Hearth's report that a Source needs a person's judgement — unavailable, changed, or
awaiting OCR review. Attention describes; it never repairs.
_Avoid_: Alert, warning, issue, error.
