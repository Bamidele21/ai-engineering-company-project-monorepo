# Nexova RAG Knowledge Base — Design

Milestone 7 · RAG & Knowledge Base · Nexova Solutions

This document explains the end-to-end retrieval-augmented generation (RAG)
stack built for Nexova's sales team. It is intentionally implementation-linked:
another developer should be able to read it and understand the stack without
digging through the code first.

## 1. Purpose and audience

Nexova's Sales Director (Marcos Ibáñez) has 18 account managers and SDRs who
repeatedly explain the same things to prospects: what each service line
includes, how pricing works, how long a search takes, and how to answer common
objections. New SDRs take weeks to answer confidently without escalating.

The knowledge base is an internal assistant for SDRs. It answers **from the
perspective of a Nexova salesperson**: confident, closing-oriented, and
traceable to the source documents. It must never invent commercial terms.

## 2. Source corpus

The four BRIEFING documents live in `docs/company-knowledge-base/`:

| File | `source_document` slug | Content |
| --- | --- | --- |
| `nexova-service-lines.en.md` | `service-lines` | Service lines |
| `nexova-pricing-model.en.md` | `pricing-model` | Pricing model |
| `nexova-hiring-process-sla.en.md` | `hiring-process-sla` | Hiring process SLA |
| `nexova-objection-handling.en.md` | `objection-handling` | Handling common prospect objections |

All files are English (`language: "en"`) and are owned by the `nexova` company
(`company: "nexova"`).

## 3. End-to-end flow

```
docs/company-knowledge-base/*.md
        │
        ▼
load_documents()                         data/process/rag.py
        │  (read + validate, key by slug)
        ▼
chunk_document() / chunk_documents()     semantic, self-contained chunks
        │
        ▼
embed(chunk_text)                        4Geeks embeddings model (1024-d)
        │
        ▼
Qdrant upsert  ──► collection: nexova_knowledge (Cosine)
        │            deterministic uuid5 point ids (idempotent)
        │
   ── query time ────────────────────────────────────────────────
        │
question ─► embed(question) ─► query_points(top-k)
        │
        ▼
retrieve()                               drop hits below RAG_MIN_SCORE
        │
        ▼
build_messages() + generate_answer()     4Geeks generation LLM
        │
        ▼
query()  ─►  POST /knowledge/query  ─►  { "answer": "..." }
```

Numbered flow:

1. **Load** — `load_documents()` reads the four Markdown files and raises
   `FileNotFoundError` if any source is missing or empty.
2. **Chunk** — each document is split into semantic units (see §4).
3. **Embed** — every chunk is embedded with the dedicated embeddings model.
4. **Index** — chunks are upserted into Qdrant with a payload and a
   deterministic id, so re-indexing overwrites instead of duplicating.
5. **Retrieve** — a question is embedded with the *same* `embed()` function,
   searched with `query_points`, and filtered by similarity threshold.
6. **Generate** — the surviving chunks are assembled into a prompt and sent to
   the generation LLM (a different model from the embeddings model).
7. **Answer** — only the generated string is returned to the client; raw
   chunks, similarity scores, and point ids never leave the server.

## 4. Chunking strategy

**Chosen strategy: semantic sub-section chunking** (not fixed character
windows). The corpus is short but rule-dense, so cutting on a character count
would separate a rule from the condition it depends on (for example, splitting
the 22% fee from its instalments or the replacement guarantee).

Implementation (`data/process/rag.py`):

1. Split the document body on blank-line blocks.
2. **Merge a `Label:` block with the list that follows it**, so a condition such
   as `Committed delivery times by search type:` stays attached to its list
   (SLA document).
3. **Split a standalone list into items only when every item is substantial**
   (`MIN_ITEM_CHARS = 80`), so independent units such as the three service lines
   become their own chunks while short bullet fragments stay together.
4. Prefix each chunk with its document title and section
   (`"<title> - <section>\n\n<body>"`), making the chunk self-contained for the
   embedding model and the prompt.
5. Drop fragments shorter than `MIN_CHUNK_CHARS = 40`.

Chunk distribution after indexing (15 chunks total, every document ≥ 3):

| Document | Chunks | Semantic units |
| --- | --- | --- |
| `service-lines` | 4 | Introduction, three service-line units, closing note |
| `pricing-model` | 3 | Headhunting, support outsourcing, corporate training |
| `hiring-process-sla` | 4 | SLA table, averages disclaimer, escalation rule, geographic caveat |
| `objection-handling` | 4 | One chunk per prospect objection |

Why this fits the corpus: each chunk is a complete commercial rule or a complete
Q/A objection, with its document and section visible. Nothing is cut mid-rule,
and the retriever can surface a specific answer (for example, the 8-week price)
rather than a whole document.

## 5. Payload and metadata

Every Qdrant point carries the BRIEFING payload plus the chunk body:

```json
{
  "id": "uuid5(nexova:<source_document>:<chunk_index>)",
  "vector": [/* 1024 floats */],
  "payload": {
    "company": "nexova",
    "source_document": "pricing-model",
    "section": "Corporate training",
    "language": "en",
    "chunk_index": 2,
    "text": "Pricing Model - Corporate training\n\nCorporate training: ..."
  }
}
```

`text` is what the prompt assembly includes. `source_document` and `section`
are what make an answer traceable.

## 6. Models and embedding practices

The stack uses the 4Geeks-provided models through the LiteLLM gateway
(`https://llm.4geeks.ai`, OpenAI-compatible under `/v1`). Embeddings and
generation are deliberately **different model ids**:

| Role | Environment variable | Model id |
| --- | --- | --- |
| Embeddings | `4GEEKS_EMBEDDING_MODEL` | `downtown-miami/openrouter/perplexity/pplx-embed-v1-0.6b` |
| Generation | `4GEEKS_LLM` | `downtown-miami/openrouter/openai/gpt-6-luna` |

- **One embedding function, two call sites.** `embed()` is used for chunks at
  index time and for the user question at query time, so both live in the same
  vector space.
- **Vector dimension:** 1024 (read from the first real embedding response, not
  hardcoded). Changing the embedding model therefore does not require a code
  change, only a re-index.
- **Distance metric:** Cosine (`Distance.COSINE` in Qdrant).
- **Preprocessing:** only whitespace stripping before embedding. No stemming or
  stop-word removal, so commercial phrasing (percentages, instalments, dates)
  is preserved exactly.
- **Indexing idempotency:** point ids are
  `uuid5(NAMESPACE_URL, "nexova:<source_document>:<chunk_index>")`. Re-running
  `setup()` upserts the same ids (no duplicates). `setup(recreate=True)` drops
  the collection first, which is the safe path after a chunking or model change.

## 7. Retrieval and threshold

`retrieve(question, *, k=5, min_score=...)`:

1. Embeds the question with `embed()`.
2. Calls Qdrant `query_points` (the `search` API was removed in qdrant-client
   1.20, so the code uses `query_points` with a `search` fallback for older
   clients).
3. **Drops every hit below `min_score`.** This is the guardrail: `top-k` alone
   would always return k chunks even when none are relevant.
4. Returns plain payload dicts (plus a `score` for logging), never raw SDK
   objects. It can return fewer than `k`, or an empty list.

**Minimum similarity threshold: `RAG_MIN_SCORE = 0.35` (cosine).**

Justification from live data against the indexed corpus:

| Query | Top score |
| --- | --- |
| "What is the capital of France?" | 0.039 |
| "What is your holiday policy?" | 0.132 |
| "Do you offer legal advice?" | 0.193 |
| Relevant questions (pricing, SLAs, objections) | 0.43 – 0.64 |

A 0.35 cutoff sits comfortably above off-topic noise (max 0.19) while keeping
relevant hits (min observed 0.43). When nothing clears it, `retrieve()` returns
`[]` and the model is instructed to say the knowledge base does not have the
information — it never invents an answer.

## 8. Generation prompt and business guardrails

`generate_answer()` sends a system prompt in the Nexova salesperson voice with
non-negotiable rules:

1. Answer only from the retrieved context; never invent prices, fees,
   instalments, timelines, guarantees, clients, or terms.
2. If the context is insufficient, say so and suggest confirming with a senior
   account manager.
3. A discount below the standard **22%** headhunting fee may never be offered;
   any such discount requires **Marcos Ibáñez's approval**.
4. Delivery times are **averages**, not guarantees. The only contractual
   guarantee is the **6-month free replacement guarantee** for headhunting.
5. Competitor questions are answered with the transparency the objection
   document requires.
6. Answer naturally and concisely; never dump raw context, metadata, chunk ids,
   or similarity scores.

If retrieval returns no context, the model is still called with an explicit
"no relevant documents were retrieved" instruction so the refusal is
model-generated and honest, not a hard-coded fallback.

`generate_answer()` is a separate function from `retrieve()`. `query()` is
literally `retrieve()` + `generate_answer()`, so a later agent (the LangGraph
milestone) can call the two steps separately without re-running retrieval or
re-wrapping the whole pipeline.

## 9. HTTP API and UI

- **Endpoint:** `POST /knowledge/query` on the Inventory API (port 8001),
  implemented in `backrooms/services/knowledge/router.py` and mounted in
  `backrooms/services/Inventory-API/main.py`.
- **Request:** `{ "question": "..." }` (trimmed; blank → 422).
- **Response:** `{ "answer": "..." }` only. Chunks, scores, and point ids are
  never returned (they may be logged server-side).
- **Failures:** validation → 422; upstream/embedding/generation failure → 503
  with `Knowledge base unavailable`.
- **UI:** `uis/backoffice/app/knowledge/page.tsx`, a Next.js page inside the
  authenticated backoffice shell (`/knowledge`, nav item 07). It posts through
  `uis/backoffice/lib/knowledge.ts` via `authorizedFetch`, and shows loading,
  error, and answer states. It reuses the existing backoffice design system.

## 10. Evaluation (Recall@3)

- Test set: `data/eval/test-queries.json` — **12 questions** covering all four
  documents, including **four real objections**.
- Harness: `data/eval/eval_rag.py` (`python -m data.eval.eval_rag`). It retrieves
  the top 3 with the similarity cutoff disabled (`min_score=-1.0`) to measure
  ranking quality, then checks whether a hit matches the expected
  `source_document` and `expected_text_contains` phrase. Phrase matching
  normalises whitespace because the Markdown corpus wraps mid-phrase.
- Result: **Recall@3 = 12/12 = 100%**, above the BRIEFING target of 80%.
- The threshold is validated separately by the off-topic questions above:
  nothing clears 0.35, so the model refuses instead of inventing.

## 11. Operations

```bash
# 1. Start Qdrant (local Compose service)
docker compose up -d qdrant

# 2. Build/recreate the collection (idempotent; --recreate drops first)
python -m data.process.rag --recreate

# 3. Run the retrieval evaluation
python -m data.eval.eval_rag

# 4. Run the unit tests (mocked, no network/Qdrant needed)
python -m pytest tests/pipelines/test_rag.py tests/pipelines/test_rag_eval.py
```

Relevant environment variables (documented in `.env.example`; real values in the
git-ignored `.env`):

```dotenv
QDRANT_URL=http://localhost:6333
QDRANT_API_KEY=
RAG_COLLECTION=nexova_knowledge
RAG_MIN_SCORE=0.35
4GEEKS_API_KEY=...
4GEEKS_BASE_URL=https://llm.4geeks.ai
4GEEKS_EMBEDDING_MODEL=downtown-miami/openrouter/perplexity/pplx-embed-v1-0.6b
4GEEKS_LLM=downtown-miami/openrouter/openai/gpt-6-luna
```

> **Docker note (important):** the `4GEEKS_*` names start with a digit, and a
> POSIX `sh` drops environment variables whose names are not valid shell
> identifiers when it spawns a child process. The Inventory API Compose service
> therefore launches uvicorn in **exec form** (`command: [uvicorn, ...]` with
> `working_dir`) instead of `sh -c "… && uvicorn …"`. Reverting to a shell
> wrapper silently removes the 4Geeks credentials from the server process and
> makes `/knowledge/query` return `503 Knowledge base unavailable`.
> `QDRANT_URL` is unaffected because it starts with a letter.

## 12. Repository map

| Responsibility | Location |
| --- | --- |
| Source corpus | `docs/company-knowledge-base/` |
| Corpus load, chunking, `embed`, `setup` | `data/process/rag.py` |
| `retrieve`, `generate_answer`, `query` | `data/pipelines/rag.py` |
| HTTP endpoint | `backrooms/services/knowledge/` |
| Query UI | `uis/backoffice/app/knowledge/` |
| Unit tests | `tests/pipelines/test_rag.py`, `tests/pipelines/test_rag_eval.py` |
| Retrieval eval | `data/eval/test-queries.json`, `data/eval/eval_rag.py` |
| Design document | `docs/rag/rag-design.md` |

## 13. Security, limitations, and next steps

- **Secrets:** the 4Geeks key lives only in the git-ignored `.env`; the API
  never returns retrieval internals to the browser.
- **Grounding:** numbers and terms are produced from retrieved chunks, but LLM
  compliance is probabilistic. The 100% Recall@3 result and the prompt
  guardrails reduce the risk; a future faithfulness check can assert that every
  number in an answer appears in the retrieved context.
- **Corpus size:** the corpus is small (15 chunks). If it grows, revisit chunk
  sizes, consider hybrid (keyword + vector) retrieval, and expand the eval set.
- **Concurrency:** retrieval/generation run synchronously in FastAPI's worker
  thread pool; for higher load, move generation to an async queue.

## 14. Submission evidence

- **Example question (salesperson):** "How much does an 8-week training program
  cost?"
- **Answer generated:** "An 8-week training program starts at **$6,200 USD** for
  groups of up to 15 people. Larger groups require a custom quote."
- **Qdrant collection:** `nexova_knowledge`
- **Chunk count after `setup()`:** 15 (service-lines 4, pricing-model 3,
  hiring-process-sla 4, objection-handling 4)
- **Chunking summary (one line):** semantic sub-section chunking that keeps each
  pricing tier, SLA rule, service line, or objection as a self-contained unit,
  prefixed with its document title and section.
- **Recall@3:** 12/12 = 100% (target ≥ 80%).
