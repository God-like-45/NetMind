# Phase 3 — RAG: Embeddings, Qdrant & Grounded Answers

**You are here if:** you say "RAG" but can't explain chunking, cosine similarity, or why the
answer isn't hallucinated.

> **⚠️ Status update (2026-11-22):** the RBAC gap described below is **closed**. `/rag/query`
> and `/rag/ingest` require authentication; roles come from the JWT → DB user via
> `get_principal` + `rag_roles_for`, `user_roles` was removed from the request body, ingest
> clamps document roles to the caller's clearance, and trusted services use `X-Internal-Key`.
> Embedding now runs in the threadpool instead of blocking the event loop, and chunking
> cannot loop forever when `overlap >= chunk_size`.
>
> The pre-filtering mechanism, chunking rationale and grounding defences below are unchanged
> and still correct.

**Open these files:**

1. `backend/netmind/rag/config.py` — 4 constants, all of them matter
2. `backend/netmind/rag/ingest.py` — chunking + embedding + upsert
3. `backend/netmind/rag/retriever.py` — the RBAC pre-filter (the best 20 lines in the repo)
4. `backend/netmind/rag/generator.py` — prompt, timeout, citations, tracking
5. `backend/netmind/api/v1/endpoints/rag.py` — the two endpoints
6. `backend/scripts/seed_knowledge.py` — the 3 seeded documents and their roles
7. `backend/netmind/mlops/llm_eval.py` — `EVALUATION_DATASET`, `LLMOpsTracker`

---

## 1. Why RAG at all

A runbook question — "how do I fix BGP flapping on this router" — has three failure modes for a
raw LLM:

1. **It doesn't know your documents.** Public models have never seen your postmortems, your
   safe CLI procedures, or your change history.
2. **It hallucinates specifics.** A plausible-but-wrong `clear ip bgp *` variant can drop
   customer sessions. In networking, a confident wrong command is an outage.
3. **It can't respect permissions.** A contractor shouldn't be able to ask a chatbot for a
   restricted security postmortem.

RAG fixes all three: retrieve only authorised, relevant text, then constrain the model to answer
**from that text only** and cite it.

**The one-line definition:** RAG = retrieval by meaning + generation grounded in what was
retrieved + citations so a human can verify.

---

## 2. The pipeline as implemented

```
seed_knowledge.py  (3 docs: runbook_bgp.md, guide_link_congestion.md, INC-2025-04_postmortem.md)
        │  POST /api/v1/rag/ingest {text, metadata, allowed_roles}
        ▼
KnowledgeIngestor.ingest_document
        ├── chunk_text(text, 500, 50)          # characters, 50-char overlap
        ├── SentenceTransformer("all-MiniLM-L6-v2").encode(chunk)   # 384-dim
        └── qdrant.upsert(collection="netmind_knowledge",
                          PointStruct(id=uuid4, vector=vec,
                                      payload={text, allowed_roles, **metadata, chunk_index}))
──────────────────────────────────────────────────────────────────────────────
query + user_roles
        ▼
KnowledgeRetriever.retrieve
        ├── embed query → 384-dim
        ├── Filter(must=[FieldCondition("allowed_roles", MatchAny(user_roles))])
        └── qdrant.search(collection, query_vector, query_filter, limit=top_k)
                                          │  exception → print("[RECOVERY] ...") → []
                                          ▼
KnowledgeGenerator.generate_answer
        ├── build context as "\n--- Source: {source} ---\n{text}"
        ├── prompt: answer ONLY from context; if absent say "I cannot answer..." ; cite sources
        ├── httpx POST {OLLAMA_HOST}/api/generate  stream=False  timeout=15.0
        ├── TimeoutException → fallback sentence + still return sources
        └── LLMOpsTracker.log_interaction(latency, prompt_eval_count, eval_count, error)
        ▼
{answer, citations[] (unique sources), model, fallback_active}
```

### Constants you must know

| Constant | Value | Why it matters |
|---|---|---|
| `COLLECTION_NAME` | `netmind_knowledge` | one collection, RBAC via payload |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | 384 dims, CPU-fast, ~80 MB |
| `chunk_size` / `overlap` | 500 / 50 chars | granularity vs context bleed |
| `VectorParams(size, distance)` | `384`, `COSINE` | must match the model exactly |
| `top_k` | endpoint default 5, agent uses 2, UI uses 3 | recall vs prompt bloat |
| timeout | `15.0 s` | the fallback trigger |
| Qdrant client port | `6334` | host-mapped to container's 6333 |

**Do not claim HNSW parameters** (`m`, `ef_construct`, `ef_search`) — the collection is created
with defaults only. The correct line is: "Qdrant indexes with HNSW by default; I didn't tune
the graph parameters, so search quality is the library's defaults."

---

## 3. Chunking — the explanation that earns points

```python
while start < len(text):
    end = start + chunk_size
    chunks.append(text[start:end])
    start = end - overlap
```

- **Why chunk at all:** a single embedding of a 50-page document is an *average* of every topic
  in it, so it matches nothing specifically. Small chunks keep semantic density high.
- **Why overlap:** a sentence cut at a boundary loses meaning. 50 characters of overlap means
  the tail of chunk *n* reappears at the head of chunk *n+1*.
- **Why 500 characters:** roughly 2–5 sentences — small enough to be specific, large enough to
  contain a complete instruction. It's a character count, not tokens, which is a real weakness:
  it can split mid-word and it ignores sentence structure.

**The senior answer to "what would you improve?"** → sentence-aware or recursive splitting
(split on headings, then paragraphs, then sentences), and store the parent section id so you can
return the surrounding section rather than a 500-char orphan. Also: a character window can split
``clear ip bgp * soft`` across chunks, which is exactly the kind of detail you don't want lost.

**Follow-up, "overlap causes duplicate retrieval?"** "Yes, adjacent chunks can both surface.
Deduplication by `source` + `chunk_index` in post-processing is the fix; right now I dedupe
citations by source string in `generate_answer`."

---

## 4. Why cosine, and why 384 dimensions

Cosine compares **direction**, not magnitude:

```
cos(u,v) = (u · v) / (||u|| · ||v||)
```

For text embeddings, direction encodes topic/meaning and magnitude is largely an artefact of
length, so cosine is the standard. Qdrant normalises internally for `Distance.COSINE`, so the
score is in `[-1, 1]` (in practice near `[0,1]` for this model).

**"Why MiniLM and not OpenAI embeddings?"** 384 dims, CPU-only, no API key, no data egress —
the last one matters in telecom: document content never leaves the host. **"What's the cost?"**
Lower retrieval quality than a large hosted model, and no multilingual strength. **"How would
you measure the difference?"** A retrieval eval: for each `EVALUATION_DATASET` query, check
whether the chunk containing the `expected_facts` appears in the top-k — recall@k. That's a
number I could produce, and it's the honest way to justify the model choice.

---

## 5. RBAC pre-filtering — your strongest RAG answer

```python
security_filter = Filter(must=[
    FieldCondition(key="allowed_roles", match=MatchAny(any=user_roles))
])
results = self.qdrant.search(..., query_filter=security_filter, limit=top_k)
```

**Pre-filter vs post-filter.** Post-filtering retrieves top-5 across everything and *then*
drops unauthorised hits — so if the 5 nearest chunks are all admin-only, the user gets zero
results even when permitted documents exist. Pre-filtering applies the predicate *during* graph
traversal, so all `top_k` slots are filled with authorised content.

**The gap that was here, and how it closed — volunteer this, it's your best security story:**
`user_roles` used to be a field in the **request body** (`rag.py` → `QueryRequest.user_roles`),
and the endpoint had no auth dependency. The filter was correct as a *mechanism* but its *input*
was attacker-controlled: send `"user_roles": ["admin"]` and you got admin documents. The chat UI
literally hardcoded `["admin","engineer"]`, which made the demo look stronger than it was.

Say: "Roles are now derived server-side from the validated JWT in `get_principal`; the body
field is gone, and ingest clamps document roles to the caller's clearance. The lesson I'd repeat
in a design review: a filter whose input is caller-controlled isn't a control. The same filter
shape takes a `tenant_id` condition unchanged when I need multi-tenancy."

If asked how you found it: "I asked what a user with no role could accomplish by editing the
request, and the answer was everything."

**Follow-up, "is the LLM trusted with the filter?"** "No. Filtering happens in the vector store
before any text reaches the prompt. The LLM never sees unauthorised content, so it can't leak
it even under prompt injection."

---

## 6. Hallucination defence

Three layers, all real:

1. **Instruction** — "Answer the question based ONLY on the provided context. If the answer is
   not in the context, say 'I cannot answer this based on the provided documentation.'"
2. **Forced citation** — "Always cite the source for your facts (e.g. `[Source: runbook_bgp.md]`)",
   plus the code independently returns `citations` from payload metadata, so the UI shows
   sources even if the model forgets to cite.
3. **Empty-context behaviour** — if Qdrant returns `[]`, the prompt has no context and the
   model is instructed to refuse. (Worth saying: "the refusal path is the honest failure mode;
   I'd add an explicit short-circuit for `context_docs == []` so we don't spend an LLM call to
   be told there's no context.")

**Follow-up, "what if retrieved context contains a prompt injection?"** "Two mitigations I have
and one I don't. Have: content is delimited with `--- Source: ... ---` markers and the
instruction scopes it to context; output is never executed, only displayed. Don't have: no
detection of instruction-like text in documents. The real defence is architectural — the RAG
answer can't take an action, so the blast radius of a successful injection is a misleading
sentence, not a network change."

---

## 7. Timeout & degradation

`timeout=15.0` on the Ollama call. On `httpx.TimeoutException`:

```python
response_text = "The AI service is currently experiencing high latency. Falling back to direct document retrieval (see sources below)."
```

and the response still contains `citations` built from the retrieved chunks. So the on-call
engineer gets the runbook sections even when the LLM is wedged. `fallback_active: True` tells
the UI to show that state.

**Follow-up, "why 15 seconds when `OllamaSettings.request_timeout` is 120?"** "Two different
timeouts for two different callers — the config default is generous for batch/agent work, while
the RAG endpoint is user-facing and must fail fast. It's an inconsistency I'd rather expose as
one named setting; today the RAG timeout is a literal in the call."

---

## 8. Evaluation & observability

`LLMOpsTracker.log_interaction` writes, per call: `prompt_version`, `model_name`,
`latency_ms`, `input_tokens` (from Ollama's `prompt_eval_count`), `output_tokens` (`eval_count`),
`failed` (0/1), and `interaction.json` with inputs+output — inside a nested MLflow run. If MLflow
is down it prints a single line instead, so observability degrades but never breaks the request.

`EVALUATION_DATASET` is **two** queries with `expected_facts` (e.g. "clear ip bgp * soft",
"Rollback the configuration", "identify recent commit"). It is a constant; no test runs it.
Say: "That's the seed of an eval set, not an eval. Turning it into recall@k over the corpus is
the next step."

`PROMPT_REGISTRY` holds one versioned prompt (`investigation_v1`) — the *concept* of prompt
versioning, with one entry. `generate_answer` hardcodes `prompt_version="rag_v1"` instead of
looking it up, so the registry isn't wired to the RAG path.

---

## 9. Q&A with follow-ups

### Q1. "Walk me through a query."

**Answer.** POST `/api/v1/rag/query` with `{query, user_roles, top_k}` → embed the query with
the same MiniLM model used at ingest → build the `MatchAny` filter → `qdrant.search` returns
scored payloads → join `text` into a context block with source headers → Ollama `/api/generate`
with `stream=False`, 15s timeout → return `{answer, citations, model}` and log latency/tokens.

**Follow-up: "Why must the query use the same model?"** "Same embedding space. A different
model produces vectors in a different geometry, so cosine similarity becomes meaningless —
results would be effectively random."

### Q2. "What happens if Qdrant is down?"

**Answer.** `retrieve` catches, prints `[RECOVERY] Qdrant unavailable`, returns `[]`. The
generator then has no context and is instructed to refuse. No 500.

**Follow-up: "Is an empty answer the right behaviour?"** "For safety, yes — better to say 'I
can't answer' than to let the LLM answer from parametric memory. For availability it's poor: a
fallback to keyword search over a Postgres copy of the docs would keep the feature alive. That's
the improvement."

### Q3. "How do you stop the RAG from answering about a different incident?"

**Answer.** Honestly, you don't scope it. The query is free text; the UI prefixes "Regarding
incident {id}:" but the retriever ignores it. Real scoping would be a payload filter on
`device_family` / `region` / `doc_type`, or retrieving incident context and injecting it as
structured fields rather than prose.

**Follow-up: "How would you add that?"** "Add `doc_type` and `device_family` to the payload at
ingest (the metadata dict is already spread into the payload, so it's free), then extend the
same `Filter(must=[...])` with those conditions. Same pre-filtering mechanism, more predicates."

### Q4. "Why store `allowed_roles` in the payload rather than a separate ACL table?"

**Answer.** Because the check must be evaluated *inside* the vector search; an external ACL
lookup would force post-filtering or a second round trip per candidate. Denormalising the ACL
into the payload keeps authorisation and retrieval in one atomic operation. The cost is that
changing a document's roles means re-upserting the points.

**Follow-up: "How would you rotate permissions then?"** "`set_payload` by a filter on `source`,
which updates all chunks for that document without re-embedding. Embeddings are the expensive
part and they don't change."

### Q5. "You claim grounding — how would you prove it?"

**Answer.** Faithfulness: for each answer, check every claim against the retrieved chunks (an
LLM judge or NLI entailment), and report the proportion supported. Plus retrieval recall@k
using `expected_facts`. Both are unimplemented; the data structure for the second already exists
in `EVALUATION_DATASET`.

### Q6. "Why Ollama instead of OpenAI?"

**Answer.** Data residency and cost. Network topology, postmortems and change history are among
the most sensitive documents a carrier holds; keeping inference local means nothing leaves the
host. The trade-off is model quality — `llama3.2:3b` at `temperature=0` is adequate for
"summarise these runbook sections" and weak at multi-step reasoning, which is why the agent
(phase 4) leans on structure and fallbacks rather than expecting the model to be clever.

---

## 10. Traps

| Don't say | Reality |
|---|---|
| "RBAC prevents unauthorised retrieval" without the caveat | Roles come from the request body; no auth on the endpoint |
| "HNSW tuned for recall" | Defaults only |
| "We evaluate RAG faithfulness" | `EVALUATION_DATASET` is a 2-row constant, unused |
| "142 documents indexed" | 3 seeded docs |
| "The upload button ingests documents" | No upload handler; ingest is a script/API call |
| "Chunking is token-aware" | Character-based, 500/50 |
| "Prompt registry drives the RAG prompt" | `rag_v1` is hardcoded in `generate_answer` |

---

## 11. Whiteboard script (60 seconds)

1. Left: documents → chunk (500/50) → embed (384) → Qdrant with `{text, allowed_roles, source}`.
2. Right: query → embed → **filter first** (`MatchAny` on roles) → top-k → context block with
   source headers → Ollama with context-only instruction and 15s timeout → answer + citations.
3. Say the fallbacks: Qdrant down → empty context → refusal; Ollama timeout → return docs anyway.
4. Volunteer what changed: "roles come from the JWT via `get_principal` now. Before that they
   were client-supplied, which made the filter decorative."

---

## 12. Self-check

- [ ] Recite the 6 constants (collection, model, 384, 500/50, timeout, port).
- [ ] Explain pre- vs post-filtering with the zero-results example.
- [ ] Explain why the same embedding model must be used at query time.
- [ ] Explain the three hallucination defences and the injection blast radius.
- [ ] State the RBAC gap before you're asked.
