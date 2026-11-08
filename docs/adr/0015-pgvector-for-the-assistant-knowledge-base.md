# ADR 0015 — pgvector in the existing Postgres for the assistant knowledge base

- **Status:** Accepted
- **Date:** 2026-11-03

## Context
The assistant answers product and help questions from a small knowledge base (tens of documents, public content only). It needs semantic search, but one more database is operational weight for a single-VM deployment.

## Decision
- Store chunks and 384-dimension embeddings in `assistant.kb_chunks` using the **pgvector** extension of the Postgres we already run and back up.
- Embeddings come from MiniLM through fastembed (ONNX, local, no network call), loaded lazily; a hashing embedder is used in tests.
- The knowledge base is built by `make index-kb` from versioned files in `data/kb`. There are no user uploads, and **no customer data is ever embedded**, so retrieval cannot cross customers (OWASP LLM08).

## Consequences
- At this size an exact scan is fast enough; an HNSW index can be added if the corpus grows.
- Backups, access control and migrations are the same as for every other table.
- The embedding model is a pinned local dependency (supply-chain note in `docs/security/llm-risks.md`).
