# What Is ACTUALLY Real — Claim-by-Claim Audit

Read this before any phase file. This is the file that stops follow-up questions from
killing you, because it removes every sentence that can be falsified by opening the code.

Legend:
- **REAL** — implemented and wired end to end.
- **PARTIAL** — code exists and runs, but with an important caveat.
- **STUB** — returns hardcoded values; no real computation.
- **UI-ONLY** — a screen with hardcoded data.
- **DOC-ONLY** — described in markdown, not present in code.

---

## 0. Status after the remediation pass (2026-11-22)

The table in §1 describes the **pre-fix** state. These findings were then fixed in code.
Use this table as the current answer; use §1 for understanding what the problem was.

| Finding | Status | What the code does now |
|---|---|---|
| Rate limiter never active | **FIXED** | Redis resolved lazily per request; limit parsed from `RATE_LIMIT_DEFAULT`; health/docs exempt; 429 with `Retry-After`; still fails open on Redis errors |
| RAG roles from request body | **FIXED** | `get_principal` derives roles from JWT → DB user; `user_roles` removed from the request schema; ingest normalises roles to the caller's clearance |
| Unauthenticated `/rag/*`, `/predictions/*`, `/agent/*` | **FIXED** | All require auth; trusted services may use `X-Internal-Key` (`INTERNAL_API_KEY`, off unless set) |
| Hardcoded JWT fallback secret | **FIXED** | Required from env; placeholder/short secret refuses to boot in production; the second hardcoded key in `security/auth.py` now delegates to it |
| Validator fails open | **FIXED** | LLM error ⇒ `is_evidence_valid=False` ⇒ re-plan/escalate; no evidence at all short-circuits without an LLM call |
| Agent tools return fabricated data | **FIXED** | All tools are read-only API clients returning `data_available: false` when there is no data; no invented metrics |
| Hardcoded `["engineer"]` in agent | **FIXED** | Caller roles and token threaded through `WorkflowState` |
| Worker marks everything CONFIRMED | **FIXED** | Escalation or confidence < 0.5 keeps INVESTIGATING with `human_approval_state=ESCALATED` |
| Two incompatible telemetry schemas | **FIXED** | Worker normalises `metrics.cpu_usage_percent` and `metric_name/metric_value` |
| Kafka events silently dropped / no DLQ | **FIXED** | Bounded retries with backoff, return value, real DLQ publish; broken incident-event serialisation fixed |
| Model never trained / `log_model` commented out | **FIXED** | `train_model.py` fits and logs both models under the queried run names; artifacts verified loadable |
| Fabricated drift + model metrics | **FIXED** | `/api/v1/models/models` returns recorded rows or `data_available: false`; no placeholder numbers |
| Random device metrics | **FIXED** | Device detail reports metrics recorded on the latest incident, with `data_available` |
| Double commit in incident creation | **FIXED** | `flush()` then a single commit for incident + audit trail |
| `graph.invoke` blocking the loop | **FIXED** | `ainvoke`; caller identity passed in |
| Frontend two API bases, wrong device path, hardcoded roles | **FIXED** | Single `API_BASE` in `lib/api.ts`, bearer propagation via `authHeaders()`, `/network/devices`, approval via the action endpoint |
| Vacuous agent test | **FIXED** | Tests cover tool authorisation, unavailable-not-fabricated, loop routing, and fail-closed validation |
| README factual drift | **FIXED** | Next 16, `netmind.main:app`, `pip install -e`, security posture section |

**Second remediation pass — telemetry, drift and read auth:**

| Finding | Status | What the code does now |
|---|---|---|
| Telemetry not persisted; metrics derived from the latest incident | **FIXED** | New `telemetry_samples` table + Alembic revision `b7c1e5d9a2f4`; the worker persists every observation from both producer schemas; device detail and a new `/devices/{id}/metrics` series endpoint read it |
| Drift fabricated | **FIXED** | `mlops/drift.py` runs two-sample KS over recorded windows (adjacent reference/current), requires ≥30 samples and a KS statistic ≥0.10, and writes real `model_health` rows via `POST /api/v1/models/drift/run` |
| Read endpoints unauthenticated | **FIXED** | `/incidents` (list/get/root-cause), `/network/*`, `/topology`, `/models` all require a principal; the frontend attaches the bearer token via `apiFetch()` and redirects to `/login` on 401 |

**Still open (unchanged, and you must say so):**

1. JWT still stored in `localStorage`; no refresh tokens, no revocation list.
2. No token-guarded UI shell: pages render, then a 401 redirect fires (a middleware guard would be cleaner).
3. Isolation Forest **fails the promotion gate**: measured recall 0.73 / PR-AUC 0.66, because
   packet-loss spikes are extreme in only 1 of 5 features and the algorithm averages over
   trees. This is a measured result, not a guess — quote these numbers, not 0.88.
4. No agent golden set or RAG faithfulness evaluation.
5. Telemetry retention/compaction: `telemetry_samples` grows unbounded. On PostgreSQL it should
   be a TimescaleDB hypertable with a retention policy (noted in the migration).
6. One INSERT per sample; batch inserts are the next step above demo volume.

---

## 1. The headline table (pre-fix state, kept for understanding)

> **Read this as history, not as your answer.** The rows about rate limiting, RAG roles,
> unauthenticated reads, the JWT default, drift, telemetry persistence, model training,
> fabricated tools and the blocking `graph.invoke` have all been **fixed** — §0 is the current
> state, and `PLAN.md` §8 is the list of sentences you must never say again. This table is here
> because understanding the defect is what makes the fix impressive.

| Claim you might make | Reality | Evidence | What to say instead |
|---|---|---|---|
| Anomaly detection uses Isolation Forest on the event stream | **STUB in the stream** — the worker uses `cpu_usage_percent > 80.0` | `workers/telemetry_worker.py` | "Detection on the stream is a threshold rule. Isolation Forest is exposed through a separate inference endpoint." |
| Isolation Forest is trained on real telemetry | **STUB** — `train_model.py` trains nothing; it returns `{"model": "IsolationForest_v1"}` and hardcoded metrics | `scripts/train_model.py` | "The training script is a scaffold: the pipeline runs and logs, but the estimator was never fitted." |
| Models are registered in MLflow registry | **DOC-ONLY / disabled** — `mlflow.sklearn.log_model(...)` is commented out | `mlops/pipeline.py` | "The pipeline logs params and metrics. Artifact logging is commented out, so there's no registry entry, and inference falls back." |
| Failure-risk prediction uses HistGradientBoosting | **PARTIAL** — it queries an MLflow run named `LightGBM_Equivalent` / artifact `xgboost_baseline`; that run does not exist, so it always falls back to a rule returning 0.92 / 0.05 | `api/v1/endpoints/predictions.py` | "The endpoint is model-agnostic: it loads whatever's in MLflow and falls back to a z-score rule if the load fails." |
| The agent retrieves evidence from telemetry, topology, config and incident history | **STUB — now FIXED (§0).** Every tool returned a hardcoded dict; all eight are read-only API clients now | `agent/tools.py` | "The tool interface and permission checks are real; the tool bodies are stubs standing in for a TSDB and graph queries." |
| The agent calls the RAG service | **REAL** — `search_runbooks` does an HTTP POST to `/api/v1/rag/query` | `agent/tools.py` | Say this one proudly; it's the one genuine tool. |
| The agent executes remediation | **REAL it does not.** It writes text into `incident.description` | `workers/incident_worker.py` | "It never executes. It proposes, a human decides." |
| Human-in-the-loop gates the agent mid-run | **PARTIAL** — the graph runs to completion; approval is a later DB transition | `agent/workflow.py`, `incidents.py` | "Approval is enforced at the API layer: the incident sits in a state that requires an authenticated operator action. The graph itself isn't interrupted." |
| RAG enforces RBAC so users can't read restricted docs | **PARTIAL — now FIXED (§0).** The filter was real, but `user_roles` came from the request body; roles are derived from the JWT now | `api/v1/endpoints/rag.py` | "Filtering happens inside the vector search. The gap is that roles are client-supplied on that endpoint — I'd derive them from the JWT." |
| RAG answers are grounded and cite sources | **REAL** — context-only prompt, refusal string, citation list from payload metadata | `rag/generator.py` | Full credit. |
| Drift detection runs KS tests | **STUB — now FIXED (§0).** `ModelHealth` existed and nothing wrote to it; `mlops/drift.py` now writes measured KS results and the endpoint reports absence honestly | `endpoints/models.py` | "The schema for drift results exists; no job populates it, and the endpoint currently returns placeholder metadata." |
| LLM interactions are tracked | **REAL** — latency and token counts logged to MLflow, fallback to stdout | `mlops/llm_eval.py` | Full credit, with the caveat that MLflow must be up. |
| Redis rate limiting protects the API | **BUG — was inactive; now enforced (§0).** `create_app()` asks for a Redis client *before* `init_redis()` runs in the lifespan, catches the `RuntimeError`, and passes `redis_client=None`, so `check_rate_limit` returns `True` always | `app.py` → `middleware.py` | "The fixed-window limiter is implemented, but it's wired before Redis initialises, so in practice it fails open. That's a known defect." |
| Kafka consumer is idempotent via Redis | **PARTIAL** — the reusable `KafkaConsumerService` does SETNX + 7-day TTL, but **no worker uses it**; workers dedup in Postgres via the unique `correlation_id` | `core/kafka.py` vs `workers/*` | "There are two layers designed: Redis SETNX in the consumer base class, and a unique correlation_id in Postgres. The workers rely on the Postgres constraint." |
| Malformed Kafka messages go to a DLQ | **STUB** — the `KafkaConsumerService` logs "Sending to DLQ" and the publish line is a comment | `core/kafka.py` | "Malformed JSON is skipped and committed. A DLQ topic is scaffolded but not wired." |
| Auth: JWT with refresh tokens | **PARTIAL** — access tokens only (30 min, HS256). `refresh_token_expire_days` exists in settings, unused | `core/security.py`, `core/config.py` | "Access-token only. Refresh is configured but not implemented — that's the next thing I'd add." |
| Auth secret comes from env only | **PARTIAL — now FIXED (§0).** Was read via `os.getenv("JWT_SECRET_KEY", "super-secret-key-change-in-production")`; the secret is required and production refuses to boot on a placeholder | `core/security.py` | Admit it: "There's an insecure fallback default. It should fail closed." |
| RBAC has four roles | **REAL — extended (§0).** `admin`, `network engineer`, `ml engineer`, operator family; enforced on write routes and now on all read routes too | `api/dependencies.py`, `incidents.py` | "Role checks exist as FastAPI dependencies. Most read endpoints are still unauthenticated." |
| Passwords are bcrypt hashed | **REAL** — `bcrypt.hashpw` / `checkpw` | `core/security.py` | Full credit. |
| Frontend calls the backend | **PARTIAL — now FIXED (§0).** The shared client only exposed `health`, two base URLs existed, and the chat hardcoded roles; there is one `API_BASE` with `apiFetch`/`authHeaders` now | `lib/api.ts`, `InvestigationAssistant.tsx` | "Two hardcoded bases, and the shared client only covers health. Fine for a demo, wrong for prod." |
| Kubeflow/Airflow orchestration | **DOC-ONLY** — `pipelines/` exists as a directory; orchestration is a Python function call | — | Don't mention orchestration airflows. |
| Terraform provisions AWS | **PARTIAL** — `terraform/main.tf` + `variables.tf` exist; read them before claiming any resource | `terraform/` | "There are Terraform manifests for the infra skeleton; nothing is deployed." |
| Runs on Kubernetes | **PARTIAL** — raw manifests + a Helm chart exist; never applied | `k8s/` | "Manifests exist; the demo runs on Docker Compose." |
| Tests enforce quality | **REAL** — pytest with a 65% coverage floor; ML tests mock the loader and assert the fallback path | `pyproject.toml`, `tests/unit/test_ml_pipeline.py` | Careful: `test_agent_state_transitions` asserts an enum equals its own string. That's not a test. |

---

## 2. Contradictions inside the repo itself

If an interviewer reads the repo (some do, in a screen-share), **you** should be the one to
raise these. Owning a defect reads as seniority.

| Contradiction | Detail |
|---|---|
| README says Next.js 14; `package.json` says Next **16.3.7**, React 19 | Say "Next 16 App Router". |
| README says `uvicorn netmind.api.main:app`; the real entrypoint is `netmind.main:app` | There is no `netmind/api/main.py`. |
| README says `pip install -r requirements.txt`; dependencies live in `pyproject.toml` | Use `pip install -e ".[ml,rag,agent,dev]"`. |
| README's data flow says generator → Kafka → anomaly detection (ML) | The simulator module (`backend/netmind/simulator/`) emits `{metric_name, metric_value}`, but the worker reads `payload["metrics"]["cpu_usage_percent"]`. With that producer the worker would read 0.0 forever. Only `data/synthetic/generator.py` matches the consumer's schema. |
| `config.py` defines topics including `netmind.incidents` | The workers publish/consume `incident-events`, which is **not** in `all_topics`. |
| `docs/architecture.md` claims TimescaleDB hypertables + pgvector | No hypertable or vector column exists; telemetry isn't persisted at all. Embeddings live in Qdrant. |
| `docs/architecture.md` claims an LSTM autoencoder | Never implemented; `torch` is commented out of `pyproject.toml`. |
| `INTERVIEW_PREP_PROMPT.md` claims telemetry topics `telemetry.metrics` / `telemetry.logs` | Real topics are `netmind.telemetry` and `incident-events`. |
| `PROJECT_AUDIT.md` says the topology port mismatch and fake predictions are open issues | Partly stale: predictions page now shows `N/A`, investigation takes `?id=`. The port issue still exists in `api.ts` (8000 default vs 8001 published). |
| Old `interview_prep/` phase files quoted "12–45 ms" inference and "35 tokens/sec" | Invented. Nothing in the repo measures those. **Deleted from these guides.** |
| `mlflow.db` is committed at repo root | It exists locally; whether it has runs is a separate question you should check before demoing. |

---

## 3. What is genuinely impressive (lead with these)

1. **Bounded self-critique loop.** The graph validates its own evidence, and the retry is
   capped (`iteration_count >= 2` → escalate). Most fresher "AI agent" projects have an
   unbounded while-loop and a token bill. You can explain termination.
2. **Structured LLM output.** `with_structured_output(PlanOutput / EvidenceValidation /
   RecommendationOutput)` with Pydantic models — not regex over prose.
3. **Two independent dedup designs.** Unique `correlation_id` in Postgres + Redis SETNX in
   the consumer base class. You can discuss at-least-once delivery properly.
4. **Falls open everywhere, explicitly.** Kafka down → log and continue. Qdrant down → empty
   context. Ollama timeout at 15s → serve the retrieved docs instead. MLflow down → rule
   fallback. That's an availability story you can defend.
5. **Per-prediction provenance.** Every prediction row stores `model_name`,
   `model_version`, `feature_version`, `inference_latency`. That's real ML governance.
6. **Pre-filtered vector search.** RBAC applied inside the HNSW traversal, not after —
   the correct answer to a classic RAG security question.
7. **Independent failure domains.** Telemetry is persisted *before* the detection rule runs, so
   a malformed rule, a bad threshold or an exception can't lose the sample; and reads report
   `data_available: false` rather than a substitute value. Both are the same instinct: absence
   of data is a state, not a licence to invent.

---

## 4. Your honest "limitations" list (memorise 4, rotate them)

1. **No golden set for the agent.** The graph is real and the tools are real, but there is no
   labelled set of incidents to score root-cause match against. This is the top gap.
2. **The model fails its own promotion gate.** Measured recall 0.73 / PR-AUC 0.66 against a
   gate of 0.85 / 0.80. Present the cause (Isolation Forest averages path length, so a fault
   extreme in 1 of 5 features still has a long path) and the fix (per-metric detectors).
3. **No scheduler for drift.** `POST /models/drift/run` computes it correctly; nothing runs it
   on a timer, so there is no continuous monitoring.
4. **Telemetry retention.** `telemetry_samples` grows unbounded and is written one INSERT per
   sample. Should be a hypertable with a retention policy and batched writes.
5. **Token handling.** JWT in `localStorage`, no refresh, no revocation list; the UI redirects
   after a 401 rather than guarding the route.
6. **No feature store.** Features are inline dicts, so training and inference could drift apart.
7. **No RAG faithfulness scoring** — citations are returned, but nothing measures whether the
   answer is supported by them.

---

## 5. The 30-minute prep ritual before an interview

1. Open `workers/telemetry_worker.py` and read the 20 lines around the threshold. Be able to
   name the threshold, the dedup key, and what happens on `IntegrityError`.
2. Open `agent/workflow.py` and trace the conditional edge out loud. Say the iteration cap.
3. Open `rag/retriever.py` and say the filter shape (`FieldCondition` + `MatchAny`).
4. Open `mlops/drift.py` and say `MIN_SAMPLES = 30`, `MIN_KS_STATISTIC = 0.10`, and why both
   conditions are required (p-values alone become significant at scale).
5. Open `api/middleware.py` and say exactly what happens when Redis is down: the rate limiter
   fails **open** by design, and the incident dedup doesn't depend on it.
6. Say the 90-second pitch from `README.md` once without notes.

If you can do those six, you will not be caught out the way you were last time.
