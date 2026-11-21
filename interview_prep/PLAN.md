# NetMind — Interview Prep Plan (rebuilt 2026-11-22)

This file replaces the old "study these seven files in order" table. It is a **schedule with
checkpoints**, not a reading list, because the failure mode last time was not ignorance — it
was confidently saying things the code didn't do. A plan that only tells you what to read
cannot catch that. This one makes you *say it out loud* and *score yourself* before an
interviewer does it for you.

---

## 0. Why the plan was rebuilt

Two things changed since the previous version, and both change your answers:

1. **The remediation pass is done.** Rate limiting is enforced, the validator fails closed,
   the JWT secret is required, `/rag/*`, `/predictions/*`, `/agent/*` require auth, the agent's
   tools are real API clients, model training fits and logs real artifacts, and the frontend
   uses one API base with a bearer token.
2. **The two "open list" items are closed.** Telemetry is now persisted per sample
   (`telemetry_samples`), device metrics and drift are computed from that history, and every
   read endpoint requires a principal.

So the answer to "what doesn't work?" has changed. If you recite the old list — "no telemetry
persistence, read endpoints unauthenticated, tools return fake data" — you are now describing
bugs that don't exist. That is the same class of error as the original problem, just in the
opposite direction, and it reads as "he hasn't looked at his own code since he wrote these
notes."

**The new shape of your honesty story:** the *pipeline* is real, the *evaluation* is the
weak part. You have a measured model that fails your own gate, and no golden set for the
agent. Lead with that.

---

## 1. Baseline — what you may now claim

Three capabilities are new since the last plan. Each one is a *better* interview answer than
the defect it replaced, because it shows you found a problem and fixed the mechanism:

| Now real | The answer it unlocks | The limit you must still name |
|---|---|---|
| Telemetry persistence: every observation written to `telemetry_samples`, one row per `(device, metric)` | "Device metrics aren't inferred from the last incident — I persist samples and read the latest per metric, plus a time-series endpoint for charts." | Plain Postgres table, no hypertable, no retention policy, one INSERT per sample. |
| Drift: two-sample KS over adjacent recorded windows, ≥30 samples, written to `model_health` | "Drift is measured on recorded traffic, not a placeholder. I require both `p < 0.05` and KS statistic ≥ 0.10 — p-values alone go significant at scale." | Manual `POST /models/drift/run`; no scheduler, so no continuous monitoring. |
| Authenticated reads: 9 read routes require a principal; frontend sends the token and redirects on 401 | "Reads are authenticated too, not just writes. Workers use a derived internal key rather than a shared password." | Token in `localStorage`, no refresh/revocation, and the UI blocks only after the 401 instead of guarding the route. |

Everything else in `WHAT_IS_ACTUALLY_REAL.md` §0 holds. Read that table once before Session 1
and once before Session 8.

---

## 2. The schedule

Nine sessions, ~75 minutes each, three days. Each session is **read → drill → checkpoint**.
Do not skip the drill; the reading is the part you already did well.

| # | Day | Session | Source | Checkpoint (pass = both) |
|---|---|---|---|---|
| 1 | 1 | Reality map + 90-second pitch | `WHAT_IS_ACTUALLY_REAL.md` §0–1, `README.md` §2 | Pitch in ≤95s with no notes; spot all 6 kill-list phrases in a written paragraph |
| 2 | 1 | Ingestion & incident creation | `PHASE_1` | Explain dedup key + `IntegrityError` path + why persistence happens before detection |
| 3 | 1 | Detection vs ML path | `PHASE_2` | State the measured numbers from memory and explain *why* packet-loss recall is 0.17 |
| 4 | 2 | RAG & retrieval security | `PHASE_3` | Draw the filter-first pipeline; explain why the filter is pre-LLM and where roles now come from |
| 5 | 2 | Agent graph | `PHASE_4` | Trace the conditional edge and name the terminate condition; describe a tool's real HTTP path |
| 6 | 2 | Backend & system design | `PHASE_5` | Explain async vs threadpool in the graph, and name what the rate limiter does on Redis failure |
| 7 | 3 | MLOps & production defence | `PHASE_6` | Answer "what would you fix first" with a ranked, costed list — not a wish list |
| 8 | 3 | Mock round, Part A | `PHASE_7` A | 30 questions, no notes, ≤2 min each, recorded |
| 9 | 3 | Mock round, Part B + scorecard | `PHASE_7` B, §6 below | Every Part B answer includes a limit; scorecard has no competency below 3 |

**If you have two hours total:** Session 1, then Session 9's Part B only, then re-read §7
(numbers) and §8 (kill list). That is the minimum viable defence.

**If you have one evening:** Session 1 → Session 3 → Session 5 → §7, §8. Skipping RAG and the
backend is acceptable only if the role is ML-focused.

---

## 3. What each drill actually is

Reading makes you *recognise* an answer. Interviews require *recall under interruption*.
Those are different skills, so every session ends with one of these:

**D1 — Cold recall (5 min).** Close everything. Write, from memory, the five facts your
session covered. Then open the file and mark each ✗. Anything marked ✗ goes in the correction
log (§5). Do not re-read before writing; the discomfort is the mechanism.

**D2 — Adversarial follow-up (10 min).** Pick three questions from the session's question bank
and answer each one *as if interrupted*: give the one-sentence decision, then stop talking.
Silence is the point — an interviewer who has to ask "and then?" is engaged, not bored.

**D3 — Teach-back (10 min).** Explain the session's mechanism to an imaginary non-ML
stakeholder in 90 seconds, no jargon. If you need jargon, you don't have the mechanism.

**D4 — Correction log (2 min).** One line per wrong claim: `claim → what's true → file:line`.
This is the highest-value artifact you will produce. Re-read it before every mock.

---

## 4. The four-part answer, with the new material

Unchanged from the previous plan, because it works:

1. **Decision** — one sentence.
2. **Mechanism** — the moving part, named.
3. **Why it matters** — the consequence.
4. **Honest edge** — the limit.

Applied to the newest code, so you have a worked model:

> **"How do you know your metrics are real?"**
>
> *Decision:* "Every telemetry observation is persisted before it's evaluated."
> *Mechanism:* "The worker normalises both producer schemas into `(metric_name, value)` pairs
> and inserts one row per pair with the producer's timestamp, then applies the CPU rule. Reads
> take the latest row per metric by `timestamp DESC`, and there's a separate series endpoint
> for charts."
> *Why it matters:* "So a detection failure can't lose the sample — persistence and detection
> fail independently — and the UI can't show a metric that was never observed; it shows
> `data_available: false` instead."
> *Honest edge:* "It's one INSERT per sample into a plain Postgres table with no retention
> policy. At demo rates that's a few rows a second; at carrier scale I'd batch inserts and
> move to a hypertable with a retention window."

That answer contains a number, a mechanism, a failure-isolation argument and a limit. It is
worth more than any algorithm you could name.

---

## 5. Spaced repetition

The correction log from D4 is the only thing you re-read between sessions.

| When | What |
|---|---|
| End of each session | Write the correction log; do not re-read the phase file |
| Start of next session | Re-answer the 3 facts you got ✗, cold, before opening anything |
| Day 3 morning | Full read of §7 (numbers) and §8 (kill list) — nothing else |
| 10 min before the interview | §8 only. Not the phase files; they will make you doubt things you know |

Correction log format — keep it in one file, newest at top:

```
✗ "drift runs on a cron" → it's a manual POST /models/drift/run → endpoints/models.py
✗ "recall is 0.88" → 0.73 measured on synthetic hold-out → PHASE_2 status banner
```

---

## 6. Scorecard — rate honestly before Day 3 ends

1 = cannot answer, 3 = answer with a limit, 5 = can defend under interruption and name the fix.

| Competency | 1 | 3 | 5 | Your score | Evidence (one line) |
|---|---|---|---|---|---|
| Streaming & idempotency | "we use Kafka" | keying → partition → ordering → dedup key | plus at-least-once vs exactly-once and the DLQ path | | |
| Detection vs ML separation | "we use Isolation Forest" | rule on hot path, model behind an endpoint | plus measured metrics and why the gate rejects it | | |
| Retrieval security | "we filter by role" | filter inside vector search, pre-prompt | plus where roles come from and what a tenant filter would need | | |
| Agent control flow | "it's a LangGraph agent" | nodes, conditional edge, iteration cap | plus why bounded self-critique beats a loop, and failure modes | | |
| Backend correctness | "FastAPI with async SQLAlchemy" | session lifecycle, pool sizing, middleware order | plus one real bug you found and how you'd catch it in CI | | |
| Observability / MLOps | "we log to MLflow" | what's logged, gate thresholds, provenance columns | plus what's missing (scheduler, labels, golden set) and the order you'd fix it | | |
| Honesty under pressure | answers confidently | volunteers a limit | corrects an overstatement in one sentence, unprompted | | |

**Below 3 in any row = do not interview yet.** Add one session on that row's file and re-rate.
A 3 is fine. A confident 5 in a row you can't defend is worse than a 2 you own.

---

## 7. Numbers you may quote

Configuration values and **measured** results. Nothing else. If a number isn't here, it isn't
yours to say.

| Value | Meaning | Where |
|---|---|---|
| 4 devices | seeded topology size | `backend/seed_topology.py` |
| 5% | anomaly injection probability, CPU 85–99% | `data/synthetic/generator.py` |
| 80.0% / 95.0% | worker CPU threshold / CRITICAL threshold | `workers/telemetry_worker.py` |
| 1 minute | incident dedup bucket (`timestamp[:16]`) | `workers/telemetry_worker.py` |
| 2 s / 5 s | telemetry emit interval (script / simulator) | `data/synthetic/generator.py`, `simulator/generator.py` |
| 7 days | Redis idempotency key TTL | `core/kafka.py` |
| 3 | max consumer retries, backoff `2**attempt` | `core/kafka.py` |
| 100 / minute | rate limit per IP (fixed window) | `api/middleware.py` |
| 10 + 20 | DB pool size / max overflow | `db/session.py` |
| 30 min | JWT access token lifetime, HS256 | `core/security.py` |
| 384 | embedding dimensions (`all-MiniLM-L6-v2`) | `rag/ingest.py` |
| 500 / 50 | RAG chunk size / overlap, characters | `rag/ingest.py` |
| 5 / 2 | default top_k / top_k used by the agent | `rag/retriever.py`, `agent/tools.py` |
| 15 s | Ollama call timeout | `rag/generator.py` |
| 2 | max re-plans before escalation | `agent/workflow.py` |
| 0.85 / 0.80 / 50 ms | promotion gates: recall / PR-AUC / latency | `mlops/validation.py` |
| **30** | **minimum samples per drift window** | `mlops/drift.py` |
| **0.10** | **minimum KS statistic for a drift verdict** | `mlops/drift.py` |
| **6 min / 1 h** | **default current / reference drift window** | `mlops/drift.py` |
| 65% | enforced test coverage floor | `backend/pyproject.toml` |
| **0.41 / 0.73 / 0.52 / 0.66** | **measured precision / recall / F1 / PR-AUC** | synthetic hold-out, n=300 |
| **1.00 / 1.00 / 0.17** | **measured per-family recall: cpu / latency / packet loss** | same run |

**The four numbers to memorise:** 0.73 recall, 0.66 PR-AUC, 0.17 packet-loss recall, and the
0.85/0.80 gate those fail. Recite them as a *result*, not a confession — "I measured it, my
gate rejected it, here's the cause and the fix" is the answer of someone who knows what a
promotion gate is for.

If asked for throughput or latency: **"I didn't benchmark it. The only latency number I record
is per-request in `predictions.inference_latency`; I'd read that rather than guess."**

---

## 8. The kill list

Say any of these and the interview is effectively over, because each is falsifiable in one
file-open.

| Never say | Because | Say instead |
|---|---|---|
| "Isolation Forest runs in the telemetry worker." | The worker is `cpu > 80.0` | "Detection on the stream is a threshold rule; the model is behind an inference endpoint." |
| "The agent autonomously remediates the network." | It writes text into `incident.description` | "It proposes with evidence; a human decides." |
| "We validated it at 92% accuracy." | No such number exists anywhere | "Measured recall 0.73 / PR-AUC 0.66 on a synthetic hold-out; my gate rejects it." |
| "Telemetry isn't stored / metrics are simulated per request." | `telemetry_samples` exists and is read | "Samples are persisted; latest-per-metric and a series endpoint read them." |
| "The read endpoints are unauthenticated." | All 9 require a principal | "Reads are authenticated too; only `/health` and login are public." |
| "The agent's tools return hardcoded data." | They're API clients returning `data_available` | "Tools are read-only API clients; the gap is coverage, not fake data." |
| "It runs on Kubernetes / is deployed on AWS." | Manifests exist, never applied; demo is Compose | "Manifests exist; the demo runs on Docker Compose, nothing is deployed." |

---

## 9. Go / no-go

You are ready when **all** of these are true without notes:

- [ ] 90-second pitch in ≤95 seconds, including one limit
- [ ] Trace a metric from simulator → incident → agent → UI, naming the file at each hop
- [ ] Recite 0.73 / 0.66 / 0.17 and explain the cause of 0.17
- [ ] Explain why roles are enforced before the prompt, not after
- [ ] Name a real bug you fixed and how you'd prevent it recurring
- [ ] Volunteer one thing that's still broken without being asked
- [ ] Scorecard: no competency below 3

If you fail one box, that's the next session. Do not add a tenth session to feel better.

---

## 10. Still open, ranked by interview risk

None of these are code bugs you can hide. Ranked by how likely they are to come up:

1. **No golden set for the agent** — "how do you know the recommendations are any good?"
   You don't. Highest-risk gap because it's the product's whole premise.
2. **Model quality fails the gate** — defensible *if* you present it as a measured result.
3. **JWT in `localStorage`, no refresh/revocation** — expected answer: httpOnly cookie + CSRF.
4. **No drift scheduler** — you run drift manually; the missing piece is a cron/cronjob.
5. **Telemetry retention** — unbounded table, one INSERT per sample.
6. **UI guards after the fact** — pages render, then 401-redirect; middleware guard is cleaner.
7. **No feature store** — features are inline dicts. Only matters for a platform-flavoured role.

Pick two to volunteer. Volunteering seven reads as no confidence; volunteering two reads as
judgement about what matters.

---

## 11. Files in this folder

- `PLAN.md` — this file: schedule, drills, scorecard, numbers, kill list
- `WHAT_IS_ACTUALLY_REAL.md` — claim-by-claim audit; §0 is the current state
- `PHASE_1` … `PHASE_7` — the material each session draws on, each with a status banner
- `README.md` — the 90-second pitch and the answer pattern
- `../PROJECT_AUDIT.md`, `../INTERVIEW_DEFENSE.md` — older, partly stale; check against §0
