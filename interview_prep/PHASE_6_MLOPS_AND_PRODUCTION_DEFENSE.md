# Phase 6 — MLOps, Delivery & Production Defence

**You are here if:** you say "MLOps" but can't say what was logged, what was deployed, or which
number is real.

> **⚠️ Status update (2026-11-22):** `mlflow.sklearn.log_model` is no longer commented out —
> `MLPipeline` logs the artifact when `train_fn` returns an estimator, and `train_model.py`
> now fits, evaluates and registers both models under the run names the API loads. Measured
> held-out detector metrics: precision 0.41 / recall 0.73 / PR-AUC 0.66, with
> `packet_loss_spike` recall 0.17 — so the gate correctly **rejects** the detector. Drift is
> still not computed, and the models endpoint now returns `data_available: false` instead of
> fabricated KS statistics.
>
> The failure-mode table, delivery tooling and scaling reasoning below remain accurate.

**Open these files:**

1. `backend/netmind/mlops/pipeline.py` — the pipeline (note the commented-out `log_model`)
2. `backend/netmind/mlops/validation.py` — the promotion gates
3. `backend/netmind/mlops/llm_eval.py` — LLMOps tracking, prompt registry, eval seed
4. `backend/netmind/ml/loader.py` — registry-vs-run loading
5. `backend/netmind/observability/telemetry.py` — what's emitted
6. `docker-compose.yml`, `backend/Dockerfile`, `docker/` — packaging
7. `k8s/` (`helm/netmind/`), `terraform/`, `monitoring/prometheus/prometheus.yml`
8. `.github/workflows/`, `.pre-commit-config.yaml`, `Makefile`

---

## 1. The MLOps story, told honestly

There are three sub-stories. Say them in this order, and label each as "implemented" or
"scaffolded".

### A. Experiment tracking — implemented

`MLPipeline.run(...)` opens an MLflow run and logs: `dvc_data_version`, `dataset_identifier`,
`model_name`, `model_version`, `training_timestamp`, `algorithm`, then metrics from `eval_fn`,
then `latency_ms`, then `status = promoted|rejected`. `MLflowSettings` points at
`http://localhost:5000`, experiment `netmind-anomaly-detection`; the compose service uses a
sqlite backend store at `/mlartifacts/mlflow.db` with artifacts in the same volume.

`ModelLoader` supports three retrieval modes: by registry stage
(`models:/{name}/{stage}`), by "latest run matching a run name"
(`mlflow.search_runs` ordered by `start_time DESC`), and by explicit run id
(`runs:/{run_id}/{artifact_path}`). That third one is what you want for auditability — a
prediction can be tied to the exact run that produced the model.

### B. Promotion gates — implemented as logic, fed with placeholders

```python
MIN_RECALL = 0.85 ; MIN_PR_AUC = 0.80 ; MAX_LATENCY_MS = 50.0
REQUIRED_SCHEMA = ["latency", "packet_loss", "cpu_utilization"]
```

`ModelValidator.validate_model(metrics, schema, latency_ms)` returns False on any breach;
`MLPipeline` then logs `status=rejected` instead of promoting. This is a real **quality gate** —
the model can't reach "production" by accident.

**But `train_model.py` supplies the gate with literals**: `mock_train()` returns a dict (never an
estimator), `mock_evaluate()` returns `{recall: 0.88, pr_auc: 0.82, precision: 0.80}` and
`35.5 ms`. And the actual artifact logging is **commented out**:

```python
# mlflow.sklearn.log_model(model, "model", registered_model_name=...)
```

So: gates real, model absent. Say exactly that, then: "the next commit is uncommenting
`log_model` and replacing `mock_train` with a fitted `IsolationForest` — the pipeline shape is
done, the estimator isn't."

### C. LLM observability — implemented

`LLMOpsTracker.log_interaction` writes a nested MLflow run per RAG call with `prompt_version`,
`model_name`, `latency_ms`, `input_tokens`, `output_tokens`, `total_tokens`, `failed` (0/1), and
an `interaction.json` artifact holding inputs and output. If MLflow is unreachable it prints one
line and continues — so observability never breaks serving.

`PROMPT_REGISTRY` holds one versioned prompt; `EVALUATION_DATASET` holds two queries with
`expected_facts`. Both are the *shape* of an eval system with almost no content.

---

## 2. What is deliberately NOT here (say it before they find it)

| Missing | Why it matters | What you'd add |
|---|---|---|
| Model artifact logging | No model to load ⇒ every inference falls back | `mlflow.sklearn.log_model` + a fitted estimator |
| A real dataset | "`dvc-commit-9f8a21b`" is a string; DVC isn't initialised | DVC-track the synthetic generator output + hash it |
| Continuous training | The trigger is `python scripts/train_model.py` | A scheduled job + drift-triggered retrain |
| Drift scheduling | `POST /models/drift/run` computes a real KS test, but nothing runs it on a timer | a cron/cronjob, plus retraining triggered by a sustained drift verdict |
| Feedback loop | Approve/reject is audited but never labels a model | Emit `(features, human_label)` to a training table |
| Golden-set agent eval | No measurement of recommendation quality | 30–50 labelled incidents, score root-cause match |
| Feature store | Features are inline dicts | Offline/online store (Feast or a table) |

**The strongest framing:** "The infrastructure for MLOps is there and the governance decisions
are there — provenance columns, promotion gates, prompt versioning, latency/token tracking. What's
missing is a fitted model and the feedback loop that would make the numbers real. I can describe
exactly what to build; I just haven't built it."

---

## 3. Packaging & delivery

**Docker:** backend is a multi-stage build (`target: runtime`), `python:3.11-slim`, source
bind-mounted in dev for hot reload. Compose files exist as `docker-compose.yml` plus a
`.backup` — say "the backup is my rollback, not a strategy."

**Everything is loopback-bound** (`127.0.0.1:<port>`), which is the one security decision in the
compose file worth praising: a dev laptop never exposes Postgres or an unauthenticated Qdrant.

**Healthchecks** on postgres (`pg_isready`), redis (`redis-cli ping`), kafka
(`kafka-broker-api-versions`), backend (`curl /health`) — with `depends_on: condition:
service_healthy`, so startup ordering is real, not `sleep 5`.

**Kubernetes:** raw manifests (`backend.yaml`, `frontend.yaml`, `config.yaml`, `ingress.yaml`)
plus a Helm chart with `Chart.yaml`, `values.yaml` and templated deployments/services. Read the
`values.yaml` before quoting replica counts or resources — and be clear it was never applied.

**Terraform:** `terraform/main.tf` + `variables.tf`. Nothing deployed. Do not name AWS resources
you haven't read in `main.tf`.

**CI:** `.github/workflows/` exists — open it before claiming what runs. Local quality gates that
definitely exist: `ruff` (with a wide rule set including bandit `S` and print `T20`), `mypy` in
strict mode, `pre-commit`, and pytest with `--cov-fail-under=65`.

**Prometheus:** `monitoring/prometheus/prometheus.yml` exists and the compose service is
commented out. So: "scraping config is written; the stack isn't running."

---

## 4. Reliability: the failure-mode table (this is your best system-design answer)

Every external dependency has a deliberate degradation path. Memorise this — it's the single most
impressive table you can produce as a fresher, because it shows you thought about failure before
production did.

| Dependency down | What breaks | What the system does | Where |
|---|---|---|---|
| Kafka (produce) | new events | logs `[RECOVERY] Kafka unreachable`, **drops** the event; API stays up | `core/kafka.py` |
| Kafka (consume) | processing | consumer stops; messages accumulate under 24h retention | design |
| Postgres | writes + reads | 500s; pool waits 30 s then errors; workers rollback and log | `db/session.py` |
| Redis | rate limit / dedup | rate limit fails **open**; SETNX dedup skipped; Postgres constraint still holds | `middleware.py` |
| MLflow | model load | rule fallback, `detector="z_score_baseline"`, still HTTP 200 | `predictions.py` |
| Qdrant | retrieval | `[RECOVERY] Qdrant unavailable` → `[]` → generator refuses | `rag/retriever.py` |
| Ollama (slow) | generation | 15 s timeout → returns retrieved docs + `fallback_active: true` | `rag/generator.py` |
| Ollama (error) | agent LLM nodes | planner/recommender use canned fallbacks; **validator fails closed** — an LLM error means the evidence is unvalidated, so the graph re-plans and then escalates | `agent/workflow.py` |

**Follow-up, "is failing open always right?"** "No — it's right for availability-critical reads
and wrong for safety gates. I'd split them: rate limiting and retrieval fail open; evidence
validation should fail closed to escalation. I have one of those wrong today."

---

## 5. Observability: what you actually emit

1. **Structured access logs** — one JSON line per request with `request_id`, `correlation_id`,
   `method`, `path`, `status_code`, `latency_ms`, `client_ip`, `type`.
2. **Request/Correlation ID propagation** — accepted from the client, generated otherwise, echoed
   in headers. The correlation id is what would stitch an API call to its Kafka event.
3. **`structlog`** configured in `core/logging.py`; `observability/telemetry.py` holds the
   OpenTelemetry surface (page claims on System Health are static strings — don't cite them).
4. **`predictions.inference_latency`** — per-inference latency persisted. This is the only
   latency number you can honestly cite, because it's produced by the system.
5. **Per-LLM-call latency and token counts** in MLflow.

**"What's missing?"** Metrics with labels (Prometheus counters for fallback rate, consumer lag,
incident-per-minute), a dashboard, and alerting on `detector=fallback` rate. Right now
observability is logs + per-row attributes, no aggregation.

---

## 6. Q&A with follow-ups

### Q1. "How do you know the model is still good in a week?"

**Answer.** Honestly: I don't — there's no drift job. The design is `ModelHealth` with
`ks_statistic`, `ks_p_value`, `reference_window`, `current_window`, `drift_threshold`, computed
by comparing a rolling current window against a stored reference. `p < 0.05` flags drift, then a
human reviews before retraining. Today the endpoint renders placeholder values when the table is
empty, which is a bug I'd fix by returning "no data" instead.

**Follow-up: "Why not auto-retrain?"** "Because retraining on drifted data can lock in the drift.
The gate should trigger *review*, and promotion should still go through the recall/PR-AUC
thresholds plus a human. Automated retraining without automated evaluation is how you ship a
worse model silently."

### Q2. "How do you roll back a bad model?"

**Answer.** Design: `model_version` is stored on every `Prediction` and `Incident`, and the loader
can fetch by registry stage or by explicit `run_id`, so rollback is repointing the stage or
pinning the previous run id — no redeploy. Currently the artifact logging is commented out, so
there's nothing to roll back to; that's the gap.

**Follow-up: "Blue-green for models?"** "Same idea at the traffic level: load both versions,
route a small percentage, compare fallback rate and operator rejection rate, promote on evidence.
The provenance columns already let me attribute results per version, so the measurement half
exists."

### Q3. "What would you monitor first in production?"

**Answer.** Four things, in order: (1) **fallback rate** on the inference endpoints — it's the
canary for "MLflow/model broke and nobody noticed"; (2) **consumer lag** per group — the canary
for the pipeline backing up; (3) **incident rate per device-minute** — the canary for a
threshold set too tight (alert fatigue) or too loose (missed faults); (4) **agent escalation
rate** — the canary for retrieval/LLM quality regressions. All four are derivable from data
already stored except lag, which needs a metrics endpoint.

### Q4. "Cost model?"

**Answer.** Marginal inference cost is ~zero because everything is local — Ollama on the GPU,
MiniLM on CPU, Qdrant in-process to the container. The cost is capacity, not tokens: GPU memory
for the LLM node, and the agent's LLM call count per incident — which is exactly what the
2-iteration cap bounds. If I moved to a hosted API, cost per incident would be
`(calls per investigation) × (prompt tokens)`, and the prompt is dominated by `evidence[]`
serialised as JSON — so token budgeting in `aggregate_evidence` would become the first
optimisation.

### Q5. "Why Docker Compose and not K8s for the demo?"

**Answer.** Compose is one command on a laptop and the failure modes are visible. The K8s/Helm
manifests exist for the deployment story — replicas, probes, resource limits — but applying them
would add a cluster to debug while I'm still changing schemas. Right call for the stage; I'd move
to K8s when I needed independent scaling of the worker pool versus the API, which is the actual
reason to split them.

### Q6. "What did you learn that you'd do differently?"

**Answer.** Three concrete things:

1. **Build the evaluation before the feature.** I built RAG and the agent before any golden set,
   so I can't prove either works. Two labelled examples in `EVALUATION_DATASET` is not an eval.
2. **One source of truth per invariant.** I have two telemetry schemas, two Kafka consumer
   implementations, and two API base URLs in the frontend. Each one cost me debugging time, and
   each is a symptom of writing the next feature before wiring the last.
3. **Wire the model before you describe it.** The training script describes a pipeline that
   doesn't load a model, so the headline feature falls back silently. "Make the ugly version
   work end to end" beats "make the pretty version exist in layers".

That third one is the honest answer to "what went wrong in your interview" energy — but only if
you say it as a lesson, not a confession.

---

## 7. Traps

| Don't say | Reality |
|---|---|
| "Models are registered and versioned in MLflow" | `log_model` commented out |
| "We have CI/CD to production" | Workflows exist; nothing is deployed |
| "Deployed on Kubernetes / AWS" | Manifests + Terraform only, never applied |
| "Prometheus and Grafana run in the stack" | Commented out in compose |
| "Drift detection is live" | Schema + placeholder endpoint |
| "DVC versions the dataset" | DVC is a dependency; the repo isn't DVC-tracked |
| Any accuracy/latency number | Only `inference_latency` per row is produced |

---

## 8. Whiteboard script (60 seconds)

1. Draw: `train script → MLflow (params/metrics) → validator gates → status promoted|rejected`.
2. Then draw the serving fork: `loader → registry stage | latest run | run id`, with the
   `try/except → rule fallback` on the side.
3. Draw the dependency table as a 2-column list and say "each dependency has a stated failure
   mode — rate limiting and retrieval fail open for availability, evidence validation fails
   closed to escalation."
4. Say the four things you'd monitor first.
5. Close with the three lessons.

---

## 9. Self-check

- [ ] State the three gate thresholds and the required schema.
- [ ] Explain the three loader modes and why run-id loading is the auditable one.
- [ ] Say "artifact logging is commented out" without flinching.
- [ ] Recite the failure-mode table for at least five dependencies.
- [ ] Name the first four production monitors.
- [ ] Give the three "do differently" lessons as engineering judgement.
