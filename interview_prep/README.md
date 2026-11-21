# NetMind — Interview Guide: start here

> **Why this folder exists:** the project was built by "vibe coding", and follow-up questions
> broke it — because the *first* answer was slightly bigger than what the code does. An
> interviewer hears "Isolation Forest detects anomalies", asks "what contamination setting, and
> which features does it score?", and there is no answer, because the model isn't on that path.
>
> Everything here is **traceable to a file in this repo**. Where something is missing, the guide
> says so and gives you a line that sounds competent instead of a line that sounds like a lie.

**→ The plan is `PLAN.md`.** Nine sessions, three days, with drills and a scorecard. This file
is the pitch and the answer pattern; `PLAN.md` is the schedule.

---

## 1. Folder map

| File | What it is |
|---|---|
| `PLAN.md` | **Start here.** Schedule, drills, scorecard, numbers you may quote, kill list |
| `WHAT_IS_ACTUALLY_REAL.md` | Claim-by-claim audit. §0 is the current state; §1 is history |
| `PHASE_1` … `PHASE_7` | The material each session draws on, each with a 2026-11-22 status banner |
| `../PROJECT_AUDIT.md`, `../INTERVIEW_DEFENSE.md` | Older and partly stale — check against §0 before quoting |

---

## 2. The 90-second pitch (say only this)

> "NetMind is an event-driven incident-response platform for telecom networks. The problem I'm
> modelling is alert fatigue: thousands of devices emit metrics, and a naive threshold monitor
> creates incidents nobody trusts.
>
> **Ingestion:** a Python simulator streams telemetry into Kafka, keyed by `device_id` so
> per-device ordering is preserved. **Persistence and detection:** a worker normalises two
> different producer schemas, writes every observation into Postgres as one row per
> `(device, metric)` *before* evaluating it, then applies the detection rule — so a detection
> failure can't lose data, and the dashboard reads recorded samples instead of inventing
> numbers. A fired rule creates an Incident with a deterministic `correlation_id`, so a
> redelivered Kafka message can't duplicate it.
>
> **Investigation:** an `incident-events` message triggers a LangGraph agent — a bounded state
> machine that plans, gathers evidence through read-only API tools, validates its own evidence,
> and either recommends or escalates after a fixed number of retries.
>
> **Knowledge:** runbook lookup goes through a RAG service over Qdrant, with role filtering
> applied inside the vector search and roles derived from the JWT, so unauthorised documents
> never reach the prompt.
>
> The backend is FastAPI with async SQLAlchemy, JWT auth on **every** data endpoint including
> reads, and Redis-backed rate limiting in middleware. Model training and LLM calls are tracked
> in MLflow behind a promotion gate on recall, PR-AUC and latency. Drift is a two-sample KS test
> over recorded telemetry windows, not a placeholder."

**Then stop.** Let them pick the thread. Every thread has an answer in `PLAN.md` §7–8.

### The three sentences that must never leave your mouth

1. "Isolation Forest runs in the telemetry worker." → **False.** The worker uses `cpu > 80.0`.
2. "The AI agent autonomously remediates the network." → **False.** It writes a text
   recommendation into the incident row. Nothing is executed.
3. "We validated it at 92% accuracy." → **False.** That was a hardcoded UI string. The measured
   numbers are recall 0.73 / PR-AUC 0.66 — and your own gate rejects them.

Full list of forbidden sentences: `PLAN.md` §8.

---

## 3. The four-part answer pattern

Use it for every question. Follow-ups die when the answer is a single blob.

1. **Decision** — one sentence. "I key telemetry by `device_id`."
2. **Mechanism** — the actual moving part. "Kafka hashes the key to pick a partition, so all
   samples for one device land in one partition in order."
3. **Why it matters** — the consequence. "One consumer per partition sees a device's full
   history, so I never need cross-partition locks to evaluate a rule."
4. **Honest edge** — the limit. "But a hot device makes its partition the bottleneck; at carrier
   scale I'd need a two-level key."

The fourth part is what makes an interviewer trust the first three. Admitting a limit scores
higher than claiming perfection, because the second is provably wrong on the next question.

---

## 4. When you genuinely don't know

Say this, exactly:

> "I didn't implement that, so I'd be guessing. My understanding of the problem is X, and the
> options I'd weigh are Y and Z. I'd want to measure before choosing."

Then move on. Never invent a number. **Never** say "it's configured for 12ms" about something
you never benchmarked — that is the exact trap that produced this folder.

---

## 5. Numbers

Only configuration values and measured results, all listed with their source file in
`PLAN.md` §7. The four to memorise: **recall 0.73, PR-AUC 0.66, packet-loss recall 0.17**, and
the **0.85 / 0.80** gate those fail.

If asked for throughput or latency: **"I didn't benchmark it. The only latency number I record
is per-request in `predictions.inference_latency` — I'd read that rather than guess."**

---

## 6. The one diagram to memorise

```
data/synthetic/generator.py          ← the producer that actually matches the consumer
        │  JSON {device_id, timestamp, metrics:{cpu_usage_percent,...}}
        ▼
   Kafka: netmind.telemetry   (key = device_id)  ── 24h retention, RF 1
        │
        ▼
workers/telemetry_worker.py
   normalise both schemas → INSERT telemetry_samples (one row per metric)
   cpu_usage_percent > 80  ──→ INSERT incident (correlation_id UNIQUE = dedup)
                                        │
                                        ▼
                         Kafka: incident-events  {action:"created"}
                                        │
                                        ▼
workers/incident_worker.py   status DETECTED → INVESTIGATING
        │
        ▼
LangGraph (agent/workflow.py):  planner → telemetry → topology → knowledge
                                → aggregate → validate ──┬─ valid → recommend
                                                         └─ invalid → re_planner (max 2)
                                          knowledge node → POST /api/v1/rag/query (JWT bearer)
                                                          → Qdrant (RBAC pre-filter) → Ollama
        │
        ▼
   incident.description = "AI Root Cause: ..." ; CONFIRMED, or ESCALATED if unresolved
        │
        ▼
   Next.js UI (apiFetch + bearer) → POST /incidents/{id}/action (approve/reject/resolve)
        │
        └── reads: GET /incidents, /network/devices/{id}, /devices/{id}/metrics,
                   /topology, /models/models  → all require a principal
```

Everything else — the MLflow models, the predictions endpoints, the drift run, the topology
viewer — hangs off this spine but is **not on the critical path**. Knowing that distinction is
worth more in an interview than any single algorithm.

---

> **Warning about the older docs in this repo:** `README.md`, `INTERVIEW_DEFENSE.md` and
> `docs/architecture.md` describe an aspirational system (TimescaleDB hypertables, pgvector,
> LSTM autoencoders, refresh tokens, model registry promotion). Those are design notes, not
> code. `WHAT_IS_ACTUALLY_REAL.md` §2 lists the exact contradictions.
