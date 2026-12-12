---
id: ADR-0028
title: Hybrid retrieval with BM25 and reciprocal rank fusion
status: accepted
date: 2026-09-28
supersedes: []
amends:
  - ADR-0019
superseded_by: null
amended_by: []
affected_components:
  - src/hearth/store.py
  - src/hearth/retrieval.py
  - src/hearth/service.py
related_decisions:
  - ADR-0008
  - ADR-0018
  - ADR-0019
  - ADR-0024
  - ADR-0031
related_commits: []
related_issues: []
related_design_notes:
  - docs/workbench-plan.md
  - docs/evaluation.md
---

# ADR-0028: Hybrid retrieval with BM25 and reciprocal rank fusion

## Context

ADR-0019 makes semantic embeddings the default retrieval path and keeps `HashingVectorIndex` as the explicit no-model path.
Embeddings find paraphrases but blur exact tokens: ADR numbers, command flags, function names, and task IDs, which are what agents search for under ADR-0024 recall.
The hashed index matches words, but it has no notion of how rare a word is, so a common word counts as much as an identifier.
SQLite in the Python runtime already includes FTS5, whose BM25 ranking weighs rare terms higher, with no new dependency.

## Decision

This record makes two decisions that stand or fall separately, plus an override.
Both apply only to retrieval, which ranks candidates; neither decides whether evidence is sufficient to cite (see the last section).

This amends ADR-0019 under ADR-0031, which must be accepted first, on two points: BM25 replaces the hashed index as the no-model path (decision 1), and hybrid retrieval replaces semantic-only retrieval as the default when embeddings are configured (decision 2).
Because the two decisions stand or fall separately, accepting only one amends ADR-0019 on that point alone.
Every other point of ADR-0019 stays in force.

### 1. BM25 replaces the hashed index as the no-model path

When no embedding model is configured, search uses SQLite FTS5 BM25 instead of `HashingVectorIndex`, which is deleted.

Justification, independent of any embedding model:
the hashed index weighs every shared word equally, so a common word counts as much as an identifier, while BM25 weighs rare terms higher and needs no new dependency, since FTS5 ships with Python's SQLite.
On the preliminary private question set, BM25 alone cited the right chunk for 22 of 28 questions; the hashed index was not measured on that set, so this decision rests on the ranking argument and on BM25 being the lexical half of decision 2.

`chunks_fts` uses the Porter stemmer over Unicode tokens, is kept in step with `chunks` by insert and delete triggers, and is backfilled once for a collection created before it existed.
It is derived data; SQLite chunks remain authoritative.

### 2. Hybrid retrieval is the default when embeddings are configured and the index is current

When an embedding model is configured and its index matches the current chunks, every search runs BM25 and semantic search and merges the two ranked lists by reciprocal rank fusion: each chunk scores the sum of 1 / (60 + rank) over the lists it appears in.
Fusion uses rank alone, so BM25 and cosine scores need no calibration against each other.
If the index is configured but does not match the chunks, search fails with the index error, following ADR-0008, rather than silently dropping to keywords.

Justification, independent of decision 1:
embeddings find paraphrases but blur exact tokens such as ADR numbers and flags, and BM25 does the reverse.
On the preliminary set, hybrid search cited the right chunk for 25 of 28 questions, against 24 for semantic search and 22 for BM25, at 0.02 s per question with the 0.6B model.
On single-identifier known-item lookups it did worse than BM25 alone (13 against 20 of 40 found first), which is why the override below exists.

### Override: keyword-only search

`hearth search --keyword` runs BM25 alone, for exact lookups; it needs no model and works while the semantic index is stale.
There is no automatic query classifier: a default and a simple override come first, and real searches decide whether routing is needed.

### The evidence check is separate

Every retrieval mode returns ranked candidates, including for questions nothing answers.
Whether any candidate is sufficient to cite is decided by the answer layer under ADR-0009, and choosing hybrid, BM25, or keyword-only does not change that.
On 2026-09-28 all six unanswerable test questions were answered with citations under every mode because the ADR-0009 gate passes on one shared word; fixing that is a separate decision.

## Consequences

Questions naming an exact identifier find a chunk containing it even when the embedding ranks it low, and a chunk both methods rank well rises above one only one method likes.
The database grows by the FTS5 index, about the size of the chunk text.
Every semantic index built before the pooling fix of 2026-09-28 reports that it needs a rebuild.
The Qwen3 reranker raised first-place answers from 18 to 23 of 28 at about 2.7 s more per question, so it stays optional and off by default; the 4B embedding model did not improve on 0.6B and is not adopted.
The question set is small and was drafted without the keeper's review, so every number here is preliminary.

## Alternatives considered

### Semantic search only

Simplest, but it misses exact identifiers, the main thing agents look up.

### Weighted sum of normalized scores

It can outperform RRF when tuned, but it needs weights calibrated on labeled data that does not exist yet, and BM25 scores are unbounded.

### Keep the hashed index as the no-model path

It would avoid a schema change, but it ranks rare and common words alike, which is the weakness BM25 fixes.

### Classify each query and route it

Routing identifier-like queries to keywords automatically may help, but it adds a component to evaluate before there is evidence it is needed; the explicit override covers exact lookups until then.
