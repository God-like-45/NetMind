# Phase 7 — Mock Interview Cheat Sheet

The night-before file. Every question here is answerable from the repo. Answers are written in
the shape an interviewer wants: **decision → mechanism → consequence → limit**.

> **⚠️ Status update (2026-11-22):** several answers in Part B described defects that have
> since been **fixed in code**. Do not present these as current bugs — present the fix, which
> is a better answer:
>
> | Part B item | Now say |
> |---|---|
> | B4 RAG roles from body | "Roles are derived from the JWT in `get_principal`; the body can't assert them." |
> | B6 rate limiter | "It's enforced now — the fix was resolving Redis lazily inside the middleware. The lesson: a control that fails silently is worse than none." |
> | B8 double commit | "Fixed with `flush()` and a single commit." |
> | B9/B10 validator | "The validator fails closed now; an LLM error routes to escalation." |
> | B7 dedup | "Both layers are real, and the agent's tools now use the API rather than returning constants." |
> | §1.5 weakest part | "Measured model quality: recall 0.73, PR-AUC 0.66, packet-loss recall 0.17 — my own gate rejects it." |
>
> Questions B1–B3, B5, B11–B15 remain accurate. The still-open list lives in
> `WHAT_IS_ACTUALLY_REAL.md` §0.

**The rule that matters more than any answer:** if a follow-up reveals you overstated something,
say "that's not right, let me correct it" immediately. Recovering in one sentence is a strong
signal. Defending a wrong claim for two minutes is fatal.

---

## Part A — 12 openers (they will ask 3–4 of these)

### 1. "Tell me about this project."
Use the 90-second pitch in `README.md`, verbatim. Do not add anything. Stop at the end.

### 2. "What problem does it solve?"
Alert fatigue and MTTR in network operations. Naive threshold monitoring produces more alerts than
humans can triage, and triage requires five tools. NetMind turns a metric into an incident with
context attached, and proposes a root cause with cited runbooks, so the human starts from a
hypothesis instead of a blank page.

**Follow-up: "How do you know MTTR improved?"** "I don't — I have no measurement. Measuring would
need operator timestamps from incident-open to resolution, which the `IncidentAudit` table could
supply but nothing computes today."

### 3. "Walk me through the architecture."
The Phase 1 whiteboard: `simulator → Kafka(netmind.telemetry) → telemetry_worker → Postgres
incident → Kafka(incident-events) → incident_worker → LangGraph → RAG(Qdrant+Ollama) →
recommendation → API → Next.js → approve/reject`.

### 4. "What's the most interesting technical part?"
The bounded self-critique loop. Most agent projects loop until the model says it's happy, which is
unbounded latency and cost. Here `iteration_count` is incremented only in `re_planner`, and at
`>= 2` the graph routes to `escalate` instead of retrying. So the worst case is 3 planning rounds,
and "I don't know" is an explicit terminal state rather than a spin.

### 5. "What's the weakest part?"
Two candidates; pick one and commit:
- **Evaluation.** No golden set, no faithfulness measurement, no held-out metrics. Two example
  queries in `EVALUATION_DATASET` is not an evaluation.
- **The ML path isn't wired.** Streaming detection is a threshold; the inference endpoint exists
  but nothing calls it, and the model was never fitted.

### 6. "Why these technologies?"
Only give a reason you can defend for 30 seconds:
- **Kafka** — burst absorption + replay, decoupling producer from consumer speed.
- **Postgres** — relational integrity between incidents, topology and audit; JSON columns for
  flexible evidence; one engine instead of three.
- **FastAPI** — async I/O, Pydantic contracts generated from the same models that validate.
- **LangGraph** — explicit control flow with a cycle and a bound; testable nodes.
- **Qdrant** — payload filtering *inside* the vector search, which is the security property I
  needed.
- **Ollama** — no data egress; telecom documents don't leave the host.

### 7. "What would you do with two more weeks?"
Ordered, each with a reason:
1. Fit and register the Isolation Forest (`log_model` + real `train_fn`), then wire the worker to
   call the inference endpoint — closes the biggest gap between claim and reality.
2. Put drift on a schedule (cron/cronjob) and retrain on a sustained verdict — the computation
   is real, the monitoring loop isn't.
3. Telemetry retention: hypertable + retention policy, and batch the per-sample inserts.
4. Build a 30-incident golden set and score root-cause match — the biggest gap in the project.
5. Token handling: httpOnly cookie + CSRF, refresh and revocation.

### 8. "What doesn't work?"
Have four ready; don't list all seven (sounds like no confidence): no golden set to score agent
recommendations; the detector fails my own promotion gate (0.73 recall / 0.66 PR-AUC); drift runs
only when called, not on a schedule; telemetry has no retention policy. Then: "the first one is
the only one I'd call a product gap — the rest are operational work."

Note what you must **not** say any more: that the agent's tools are stubs, that rate limiting is
inactive, that the validator fails open, or that telemetry isn't persisted. All four were fixed,
and repeating them makes you look like you haven't read your own repo.

### 9. "How is this different from a Grafana + PagerDuty setup?"
Those detect and notify; the triage is still human. Here the incident carries a *hypothesis with
evidence and citations*, generated from the device's own history plus your runbooks, with role
filtering so a junior can't read a restricted postmortem. It's the difference between "CPU is hot"
and "CPU is hot, this happened four minutes after a BGP policy change, here's the runbook section
and the rollback command".

### 10. "What's simulated?"
Telemetry (a Python generator with injected faults), agent tool outputs for telemetry/topology/
config (hardcoded dicts), and device-detail metrics (`random.uniform`). Real: Kafka flow, DB
writes, dedup, the LangGraph execution, the RAG retrieval against Qdrant, the Ollama call,
auth/RBAC dependencies.

### 11. "Scale it to 50k events/sec."
Partitions → consumers → writes, in that order. Partition by `device_id` to 12+, N worker
replicas in the group, batch inserts, and stop putting telemetry in Postgres — TSDB for metrics,
Postgres only for incidents/topology. Then the write bottleneck becomes the incident insert, which
is low-volume. Mention that at that rate you also need pre-aggregation before the rule runs,
otherwise you're evaluating 50k `if`s per second for nothing.

### 12. "Why should I believe the AI part works?"
Careful, honest answer: "You shouldn't believe it improves MTTR — I haven't measured that. What I
can show is the mechanics: grounded prompt with a refusal path, citations from payload metadata,
schema-constrained output, a bounded loop, and fallbacks that return retrieved documents when the
LLM times out. The evaluation is what's missing, and I'd build it before claiming impact."

---

## Part B — 15 brutal follow-ups (the ones that broke you last time)

### B1. "Isolation Forest — which features, and what's your contamination?"
"I never fitted the estimator, so there's no feature list or contamination value. The intended
schema is `latency, packet_loss, cpu_utilization` (enforced by `ModelValidationConfig.
REQUIRED_SCHEMA`), and I'd set contamination from observed incident rate rather than guessing."
**Never invent a contamination value.**

### B2. "Then how does the demo detect anything?"
"A CPU threshold in the worker: `cpu > 80`, CRITICAL above 95. That's path A. Path B is the model
endpoint. I keep them separate deliberately — cheap deterministic detection on the hot path,
model scoring as a service."

### B3. "Your agent's tools return fake data. Isn't the whole investigation fake?"
"They used to, and that was the worst possible design — it looked like it worked. Now every tool
is a read-only client that either returns recorded data or `data_available: false`. The graph
executes, the LLM is called at three nodes, RAG is a real round trip to Qdrant, and the
recommendation is written to the incident. So the pipeline and its evidence path are real; what's
missing is evaluation, not data."

### B4. "Who can read the admin-only postmortem?"
"Nobody without the admin role: the Qdrant filter excludes their vectors before the LLM sees
anything, and roles now come from the validated JWT in `get_principal` — the body can't assert
them, and ingest clamps document roles to the caller's clearance. An earlier version took roles
from the request body, so any caller could claim admin and the filter became decorative. I fixed
it by deriving them server-side."

### B5. "Show me where you prevent prompt injection."
"I don't detect it. I bound the blast radius: retrieved content is delimited and scoped by
instruction, and the output is never executed — it's text written to a database column for a human
to read. For a system that could take actions, I'd need an allowlist of actions and a separate
confirmation channel."

### B6. "Your rate limiter — is it working?"
"No. `create_app()` resolves the Redis client before the lifespan's `init_redis()` runs, catches
`RuntimeError`, passes `None`, and `check_rate_limit` returns True unconditionally. Implemented,
not effective. Fix: resolve lazily in `dispatch`."

### B7. "At-least-once means duplicates. Where do you dedupe?"
"Two layers. Authoritative: a unique index on `incidents.correlation_id`, computed as
`high-cpu-{device_id}-{minute}`; the INSERT fails, we roll back, commit the offset, done.
Secondary: Redis `SETNX` with a 7-day TTL in `KafkaConsumerService` — though no worker actually
uses that class, so it's the pattern I'd standardise on, not the one in production."

### B8. "Two commits in one handler — why?"
"It used to be two, to get the generated id before inserting audit rows — which meant a crash
between them left an incident with no audit trail. It's `flush()` plus a single commit now: I get
the id without ending the transaction, so incident and audit rows are atomic."

### B9. "Why does the agent's validator matter if it's also an LLM?"
"It's weak self-critique, and it used to fail open on exception — an LLM error counted as valid
evidence. That's fixed: an error now means unvalidated evidence, which re-plans and then
escalates. And when there's no evidence at all it short-circuits without burning an LLM call. The
structure is right: a separate node with a boolean verdict and a bounded retry is what makes
'I'm not confident, escalate' a first-class outcome. The upgrade is a rule-based precondition
plus a labelled set to measure agreement with operators."

### B10. "What happens if Ollama is down mid-investigation?"
"Planner falls back to a canned 3-step plan, validator sets `is_evidence_valid=True` (the bug),
recommender returns `finding="Unable to generate via LLM", confidence=0.0, risk=UNKNOWN`. The
graph never crashes — but it also produces a recommendation with zero evidence, and the worker
still marks the incident CONFIRMED. That's the chain I'd fix first."

### B11. "Is this really human-in-the-loop?"
"The human decision is enforced, but not inside the graph. The AI writes text; approval is an
authenticated `POST /incidents/{id}/action` gated by a role dependency and recorded in
`IncidentAudit` with the acting user id. There's no checkpointer or `interrupt_before`, so the
graph can't pause mid-run — that's the more correct design for a long investigation and it's on
my list."

### B12. "How do you handle schema evolution across services?"
"Pydantic schemas in `backend/netmind/schemas/` are the contract, versioned under `/api/v1`, and
DB changes go through Alembic with real downgrades. What I don't have is versioned Kafka event
schemas — `TelemetryEvent` is a Pydantic model with no schema registry, so a producer change is a
breaking change discovered at runtime. Confluent Schema Registry with backward compatibility
would be the fix."

### B13. "What's the p99 latency?"
"I never benchmarked, so I won't quote one. What I do record is `predictions.inference_latency`
(per-inference, in the DB) and `latency_ms`/token counts per LLM call in MLflow. The only hard
bound in code is the 15-second Ollama timeout."

### B14. "Why is there a `confidence: 0.95` in the worker?"
"Because I wanted a severity signal before any model existed. It's a literal, not a calibrated
probability — calling it confidence is misleading, and I'd rename it `rule_match_confidence` or
derive it from how far over threshold the value is."

### B15. "If I deleted Kafka, what breaks?"
"`telemetry_worker` has nothing to consume, so no incidents are created — the agent never runs,
the UI shows an empty list. Auth, topology, and the RAG endpoints keep working because they're
request/response. That's the real dependency graph: Kafka is on the critical path for detection,
not for the API."

---

## Part C — Red-flag phrases (never say)

| Phrase | Why it's fatal | Say instead |
|---|---|---|
| "It's production-ready" | It isn't; they'll test it | "It's demo-ready; here's what production needs" |
| "The AI decides" | It writes text | "The AI proposes; a human authorises" |
| "92% accuracy" | Hardcoded string | "No measured accuracy; here are the gates I'd use" |
| "Real-time streaming ML" | Threshold rule | "A streaming rule, with an inference endpoint alongside" |
| "Microservices" | One backend container | "A modular monolith with two consumer processes" |
| "It scales horizontally" | Only true for stateless parts | "The consumers scale by partition; Postgres is the ceiling" |
| "We use Kubernetes" | Manifests only | "Helm manifests exist; the demo is Compose" |
| "Best practice" | Empty | Name the trade-off you chose |
| "I vibe-coded it" | Undercuts you | "I built it iteratively and I'm strongest on the parts I've debugged" |
| "It's just a demo" | Sounds like regret | "It's a scoped implementation; here's the boundary" |

---

## Part D — Three stories for behavioural rounds

### Story 1 — "A bug you found and fixed" (use the rate limiter)
Symptom, diagnosis, fix, lesson.
"'My API is protected by rate limiting' was on my own feature list — then I traced the startup
order and found the middleware was constructed before Redis initialised, caught the RuntimeError,
and silently disabled itself. Nothing failed; it just never limited. The fix is resolving the
client lazily, but the lesson was bigger: a control that fails silently is worse than no control,
because it changes what you believe about the system. I now make safety controls fail loudly and
availability controls fail open — deliberately, per control."

### Story 2 — "A design decision you'd defend" (use the bounded loop)
"The naive agent loop is 'keep going until the model is satisfied'. That's unbounded cost and
latency and it has no honest terminal state. I made the retry counter live in exactly one node,
so the graph has a provable ceiling of two re-plans, and 'escalate to a human' is an explicit
edge rather than an exception. The trade-off is that a genuinely solvable case gets escalated —
I accepted more escalations in exchange for a bounded worst case. If escalation rate turned out
high, I'd tune the cap with data rather than remove it."

### Story 3 — "Something you'd do differently" (use the evaluation gap)
"I built retrieval and the agent before building any way to measure them, so I can't prove either
works — I can only show the mechanics. If I rebuilt it, the first commit after the schema would be
a twenty-incident golden set with expected root causes, so every subsequent change had a score.
The uncomfortable part is that adding evaluation now is harder than it would have been then,
because I have to reconstruct ground truth I could have captured as I went."

---

## Part E — 6 questions to ask them (asked well, these are points)

1. "How do you evaluate a model before it goes near production — is there a golden set and who
   owns it?"
2. "When an LLM feature degrades, how do you detect it before users complain?"
3. "Where does human approval sit in your architecture — application layer or workflow engine?"
4. "How do you handle schema evolution between services — registry, or versioned contracts?"
5. "What's your on-call signal for a silent failure — a component that's up but doing nothing?"
6. "For this role, is the emphasis on model quality or on the platform around the model?"

Question 5 is the one that lands, because you just lived it with the rate limiter.

---

## Part F — Final checklist (10 minutes before the call)

- [ ] Read `WHAT_IS_ACTUALLY_REAL.md` §1 table once.
- [ ] Say the 90-second pitch out loud, once, timed.
- [ ] Say the four numbers: `cpu > 80`, minute-bucket dedup, 2 re-plans, 500/50 chunking.
- [ ] Say the three gaps you'll volunteer: no eval, ML not wired, RAG roles from body.
- [ ] Say the rate-limiter bug in one sentence.
- [ ] Have the diagram in `README.md` §6 in your head — draw it if offered a whiteboard.

**If you blank on a question:** "Let me think about the mechanism rather than guess." Then reason
from the code you've read. Reasoning aloud scores better than a confident wrong answer, every
single time.
