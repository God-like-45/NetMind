# Phase 2 — Machine Learning, Anomaly Detection & Fallbacks

**You are here if:** you can't explain Isolation Forest, or you can't explain why the
pipeline "uses ML" when the worker is an `if` statement.

> **⚠️ Status update (2026-11-22):** `train_model.py` now fits and logs real estimators under
> the run names the API queries, so Path B returns model scores instead of always falling
> back. Measured on a synthetic hold-out (n=300 anomalies): **precision 0.41, recall 0.73,
> F1 0.52, PR-AUC 0.66**, with per-family recall **cpu_saturation 1.00, latency_degradation
> 1.00, packet_loss_spike 0.17**. The promotion gate therefore **FAILS** (needs recall ≥0.85,
> PR-AUC ≥0.80) — that is the correct outcome and a strong answer if you explain the cause:
> Isolation Forest averages path length over trees that each inspect one random feature, so a
> fault extreme in only one of five features still has a long average path. Quote these
> measured numbers instead of the old placeholders.
>
> Everything below about how the two paths differ, the scoring maths and the gate criteria
> is still accurate.

**Open these files:**

1. `backend/netmind/workers/telemetry_worker.py` — what detection **actually** runs
2. `backend/netmind/api/v1/endpoints/predictions.py` — the real ML path (two endpoints)
3. `backend/netmind/ml/loader.py` — how a model is fetched from MLflow
4. `backend/netmind/schemas/prediction.py` — the request/response contracts
5. `backend/netmind/models/ml.py` — `Prediction`, `AnomalyDetection`, `ModelHealth`
6. `backend/scripts/train_model.py` — the training script (read it; it trains nothing)
7. `backend/tests/unit/test_ml_pipeline.py` — what the tests actually assert

---

## 1. The honest architecture of "the ML" here

There are **two separate detection paths** and you must never merge them in an answer.

### Path A — the stream rule (this is what makes incidents)

```python
if cpu > 80.0:
    severity = "CRITICAL" if cpu > 95.0 else "HIGH"
    confidence = 0.95          # hardcoded, not from a model
```

This is a **static threshold**. No model, no features, no scoring. It's the thing the whole
demo runs on.

### Path B — the inference API (this is what has ML in it)

`POST /api/v1/predictions/anomaly` and `POST /api/v1/predictions/failure-risk` are called by
nothing in the running system — no worker, no frontend. They exist as a service endpoint: you
post a feature dict, it loads a model from MLflow, scores it, persists a row, and returns the
score with `detector` / `detector_version` provenance.

**The one-sentence framing to use:**
> "I have two detection tiers. The streaming tier is a deterministic threshold so the pipeline
> is always available and cheap. The inference tier is a service that loads models from MLflow
> and does per-entity scoring with full provenance. Tier two isn't wired into tier one — that's
> the integration gap, and it's deliberate: I didn't want a model on the hot path before I had
> evaluation numbers for it."

That answer is true, plausible, and survives "why isn't it wired?" because you just answered
that.

---

## 2. Path B in detail (the part with real mechanics)

### `POST /api/v1/predictions/anomaly`

```python
model = loader.get_latest_run_model("netmind-anomaly-detection", "Isolation Forest", "isolation_forest")
df = pd.DataFrame([features])
score = -float(model.score_samples(df)[0])
return score, "isolation_forest", "latest", latency_ms
```

Note what's real and what isn't:
- **Real:** the MLflow lookup by experiment name → run name → artifact path; the sign flip
  (`score_samples` returns negative values, higher = more normal, so negating makes
  higher = more anomalous); the latency measurement; the DB write.
- **Not real:** the run it asks for doesn't exist (`train_model.py` never logs a model), so
  this raises and falls into the `except`.

### The fallback — and why it's the best thing to talk about

```python
except Exception:
    if "rolling_mean_latency" in features and features["rolling_mean_latency"] > 150.0:
        return 1.2, "z_score_baseline", "1.0.0", latency
    if "rolling_z_score_cpu" in features and features["rolling_z_score_cpu"] > 3.0:
        return 0.8, "z_score_baseline", "1.0.0", latency
    return 0.1, "isolation_forest", "fallback", latency
```

The response carries `detector` and `detector_version`, so a caller can tell a model score from
a rule score. **That's ML governance**: a prediction never lies about its own provenance, and
the row is persisted with it.

### `POST /api/v1/predictions/failure-risk`

Same shape, but `predict_proba(df)[0][1]` → probability, thresholded at 0.5. It asks for run
`LightGBM_Equivalent` / artifact `xgboost_baseline` and reports `model_name` as
`hist_gradient_boosting` only in the success branch; the fallback returns `(1, 0.92)` if
`rolling_z_score_cpu > 4.0`, else `(0, 0.05)`.

**Trap:** `0.92` is a hardcoded fallback constant, and coincidentally the same-ish number that
used to appear in the UI as "92.4% accuracy". If an interviewer has seen the old README, say:
"the 0.92 in that endpoint is a rule fallback, not measured accuracy. There is no accuracy
metric in this system."

### Feature schema

The endpoints take a `Dict[str, float]`; the code only ever branches on
`rolling_mean_latency` and `rolling_z_score_cpu`. The documented feature set
(`docs/architecture.md`, `mlops/validation.REQUIRED_SCHEMA`) is
`latency, packet_loss, cpu_utilization`.

---

## 3. Isolation Forest — the explanation you must own cold

**The idea in one line:** anomalies are *few and different*, so a random split isolates them in
fewer cuts than a dense cluster of normal points.

**Mechanism:**

1. Build `n_estimators` (e.g. 100) random trees. Each tree:
   - picks a random feature `q`;
   - picks a random split value `p` between that feature's min and max in the subsample;
   - recurses until each point is alone or a depth limit is hit.
2. For a point `x`, record the path length `h(x)` in each tree and average: `E(h(x))`.
3. Score:

```
s(x, n) = 2 ^ ( - E(h(x)) / c(n) )
c(n) = 2·ln(n-1) + 0.5772 - 2(n-1)/n      # average path length of an unsuccessful BST search
```

4. Read it: short path ⇒ `s → 1` ⇒ anomaly. Long path ⇒ `s → 0` ⇒ normal. `s ≈ 0.5` ⇒ no
   separation in the sample.

**Why not supervised:** labelled telecom faults are rare and non-stationary — a new failure
mode has no training label. Unsupervised is the only option with zero labels.

**Why not an autoencoder:** needs tuning + a torch runtime, gives reconstruction error you then
have to threshold anyway, and the latent space isn't explainable to an on-call engineer. Say:
"I chose the model I could defend to a network engineer at 3am."

**`contamination`:** the prior fraction of anomalies. It sets `offset_` (the decision
threshold) from the score distribution. **Do not claim a value — the estimator is never fitted
in this repo.** If asked: "I never set it because the model was never fitted; my rule-of-thumb
would be to set it from observed incident rate, then tune on operator feedback."

---

## 4. The z-score feature and why it matters more than the model

```
z = (x - μ_rolling) / σ_rolling
```

A CPU of 75% is meaningless alone — it's normal for a busy router and alarming for an idle one.
`z = 3.4` means "3.4 standard deviations above this device's own recent behaviour", which is
comparable across devices with different baselines. It's also the fallback's trigger, so this
formula is load-bearing in code, not just in slides.

**Follow-up, "why not just z-score everything and skip the model?"** Because z-score assumes
roughly unimodal, stationary behaviour, it's univariate (one metric at a time), and it misses
*correlated* anomalies (latency up + throughput down + CPU normal). Trees capture interaction;
z-scores don't.

---

## 5. Metrics & evaluation — what you may and may not claim

**You may claim:** `mlops/validation.py` defines promotion gates —
`MIN_RECALL = 0.85`, `MIN_PR_AUC = 0.80`, `MAX_LATENCY_MS = 50.0`, required schema
`["latency","packet_loss","cpu_utilization"]`. `ModelValidator.validate_model` returns False if
any gate fails, and `MLPipeline` logs `status=rejected` instead of promoting.

**You may not claim:** any held-out accuracy, precision, recall, PR-AUC or latency number.
`train_model.py`'s `mock_evaluate` returns `{recall: 0.88, pr_auc: 0.82, precision: 0.80}`,
latency `35.5` — **these are literals written to pass the gate.** If asked "where did 0.88 come
from?", the answer is "nowhere — that script is a scaffold; it doesn't fit an estimator. The
gate logic is real, the inputs are placeholders."

**Why precision-recall and not accuracy?** Because anomalies are rare: a model that always says
"normal" scores ~99.9% accuracy while catching nothing. PR-AUC summarises performance on the
positive class under that imbalance; recall is the one you tune for a NOC because a missed
outage costs more than a false page.

**Why PR-AUC over ROC-AUC here?** ROC-AUC stays optimistic under heavy class imbalance because
the true-negative count is huge; PR-AUC focuses on the rare positive.

---

## 6. Drift — the shape of the right answer

Nothing computes drift. `ModelHealth` has columns for it (`ks_statistic`, `ks_p_value`,
`reference_window`, `current_window`, `drift_threshold`) and `GET /api/v1/models/models`
returns a **fabricated** KS record when the table is empty (p-value 0.32, statistic 0.045).

So say: "The schema for drift exists and the endpoint knows how to render it, but there's no
job computing it, and when the table is empty the endpoint returns placeholder values — I'd
call that a bug, not a feature. The computation I'd add is a two-sample KS test between a
reference window and the current window per feature; `p < 0.05` means the distributions differ,
which is the trigger for retraining review."

**Follow-up: "Why KS?"** Distribution-free, doesn't assume normality, works on continuous
features, cheap. **"Its weakness?"** Sensitive to large `n` — with enough samples, trivial
differences become significant, so you need an effect size (e.g. PSI or the KS statistic
itself) alongside the p-value, not the p-value alone.

---

## 7. Q&A with follow-ups

### Q1. "Walk me through how a metric becomes a detections row."

**Answer.** There are two answers, be explicit. Streaming: CPU > 80 in the worker → Incidents
row, no `predictions`/`anomaly_detections` row. Inference API: POST features → loader pulls
model → `score_samples` → negate → INSERT `AnomalyDetection(device_id, metric, observed_value,
anomaly_score, threshold, detector, detector_version)` → return with latency.

**Follow-up: "So your anomalies table is empty in normal operation?"** "Yes. It fills only if
something calls the endpoint. Nothing does today."

### Q2. "Your model is unavailable. What does the user see?"

**Answer.** A 200 with a rule-based score and `detector="z_score_baseline"`. No 500. The
endpoint's outer `except` only catches DB failures and returns 500. So availability is
preserved and the degradation is *visible in the payload*.

**Follow-up: "Isn't silently degrading dangerous?"** "It would be if it were silent. The
detector name and version are in the response and in the DB row, so a report can exclude or
flag fallback scores. The gap is there's no metric counting how often the fallback fires —
that's the alarm I'd add."

### Q3. "How do you set the anomaly threshold of 0.5?"

**Answer.** Honestly: it's hardcoded, and it's not how Isolation Forest is meant to be used.
For Isolation Forest you'd use the estimator's `offset_` from `contamination`, or calibrate on
a labelled sample. The `threshold` column exists so the value used is recorded per detection —
which is the important part, because it makes threshold changes auditable.

**Follow-up: "So 0.5 is wrong?"** "It's a placeholder. The scoring function's range depends on
the data; a fixed 0.5 across devices with different baselines wouldn't hold. I'd compute
per-device thresholds from historical percentiles and record which one fired."

### Q4. "Why not LSTM/Transformer for time series?"

**Answer.** Three costs: inference latency on CPU, an extra runtime (torch is commented out of
`pyproject.toml` deliberately), and explainability to operators. Also, sequence models need
history — I don't persist telemetry, so there's no window to feed them. That last point is the
real blocker.

**Follow-up: "What would make you switch?"** "Persisting telemetry first. Then if PR-AUC on
Isolation Forest plateaus and I can show the misses are temporal — gradual degradation the
point-wise model can't see — a sequence model earns its cost. Measuring before choosing."

### Q5. "How do you handle class imbalance?"

**Answer.** Detection is unsupervised, so there are no labels to imbalance. For the risk model,
imbalance shows up in the metric choice: PR-AUC rather than accuracy or ROC-AUC, and recall as
the primary gate. The fallback thresholds are set to be conservative (0.92 vs 0.05) precisely
to avoid noise.

**Follow-up: "And the 5% injection rate — is that realistic?"** "No, it's deliberately high so a
demo shows incidents within minutes. Real anomaly rates are far below 1%. That's why the
`contamination` argument can't just be set to 0.05."

### Q6. "How would you evaluate this end to end?"

**Answer.** Three levels, none of which exist yet: (1) detector — precision/recall on synthetic
ground truth (the generator knows when it injected); (2) RAG — faithfulness and context recall
against `EVALUATION_DATASET`'s `expected_facts`; (3) agent — did the recommendation reference
the injected fault, and how many iterations did it take. Level 1 is cheapest and I'd start
there because the generator gives free labels.

**Follow-up: "You have labels from the generator — so why not supervise?"** "Because the labels
are the *simulator's* anomalies, and a model trained on them would learn the simulator's
generator function, not network behaviour. It's useful for evaluation, not training."

---

## 8. Traps

| Don't say | Reality |
|---|---|
| "Isolation Forest detects anomalies in the stream" | Threshold rule |
| "92.4% accuracy" / any accuracy figure | No evaluation exists; 0.92 is a fallback constant |
| "The model is trained and registered" | `log_model` is commented out |
| "We detect drift with KS tests" | Schema only; endpoint returns placeholders |
| "`confidence = 0.95` is the model's confidence" | Literal in the worker |
| "Memory exhaustion prediction" | UI text only; there's `memory_utilization` in the generator but no model uses it |
| "Contamination = 0.01" | Never fitted; never set |

---

## 9. Whiteboard script (60 seconds)

1. Two lanes. Left lane: `cpu > 80` → incident. Say "deterministic, always available, cheap."
2. Right lane: POST features → MLflow lookup → `score_samples` → negate → persist with
   `detector` + `detector_version`.
3. Draw the `try/except` as a fork: exception → z-score rule (`latency>150` → 1.2,
   `z_cpu>3` → 0.8) → still returns 200 with a provenance tag.
4. Say the gate: "promotion requires recall ≥ 0.85, PR-AUC ≥ 0.80, p50 latency ≤ 50 ms,
   and a schema check."
5. Admit: "the estimator was never fitted, so in practice tier two always falls back."

---

## 10. Self-check

- [ ] State the streaming threshold and the two fallback thresholds without notes.
- [ ] Derive `s(x,n)` and explain what a short path means.
- [ ] Explain `score_samples` sign and why you negate it.
- [ ] Explain why PR-AUC, not accuracy.
- [ ] Say "the model was never fitted" without hesitating — and follow it with the gate logic,
      so it reads as honesty rather than a hole.
- [ ] Explain what `detector_version` buys you.
