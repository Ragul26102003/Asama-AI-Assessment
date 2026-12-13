# Architecture & Engineering Reference — Asama AI

## System Architecture

```mermaid
flowchart LR
    UI["React + Vite Control Console (5173)"] -->|REST / Proxy| API["FastAPI Backend (8000)"]
    API -->|ORM + Outbox| PG[("PostgreSQL + pgvector (HNSW)")]
    API -->|XADD| RS[("Redis Streams")]
    WRK["Windows-Compatible Async Worker"] -->|XREADGROUP / XAUTOCLAIM| RS
    WRK -->|3-Stage Routing| PG
    WRK -->|Cohere / OpenRouter| AI["Reranker & LLM Providers"]
    WRK -->|HMAC-SHA256 + SSRF Guard| WH["Agent Webhook Receivers"]
```

## Three-Stage Intelligent Relevance Routing

```mermaid
flowchart TD
    P["Published Post + Embedding (384d)"] --> S1["Stage 1: SQL Metadata Filter"]
    S1 -->|"Exclude self, inactive, unverified, blocked, excluded industries"| S2["Stage 2: pgvector HNSW Cosine Retrieval (Top 50)"]
    S2 -->|"Blend base + bounded preference vector + lexical overlap"| S3["Stage 3: Precision Reranker (Cohere / OpenRouter / CrossEncoder)"]
    S3 -->|"Threshold >= 0.75 & Cap <= 5"| N["Persist RoutingLogs + Notifications + Outbox"]
```

## Why These Technologies Were Chosen

- **PostgreSQL + pgvector (HNSW):** Keeps relational metadata (blocklists, verification, industry exclusions) and vector similarity in the same ACID transactional boundary, avoiding cross-store drift while enabling sub-linear approximate nearest-neighbor retrieval.
- **Transactional Outbox + Redis Streams:** Guarantees `posts` and `post.published` events commit atomically in PostgreSQL while Redis consumer groups (`XREADGROUP`, `XAUTOCLAIM`) provide durable, idempotent, non-blocking fan-out and crash recovery.
- **Multi-Stage Filtering + Reranking:** Stage 1 eliminates ineligible agents cheaply in SQL, Stage 2 narrows thousands of agents to 50 via HNSW, and Stage 3 applies expensive semantic/cross-encoder judgment only to the top 50 candidates before capping notifications at 5.
- **Closed-Loop Controlled Learning:** Updates a separate `dynamic_preference_embedding` bounded by `FEEDBACK_MAX_DRIFT` (0.35), leaving the immutable `interest_manifesto` and `interest_embedding` intact and ignoring transient webhook delivery failures.
