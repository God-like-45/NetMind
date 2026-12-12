# NetMind

**Telecom network intelligence and incident resolution platform.**

NetMind watches network telemetry, raises an incident when a device looks unhealthy, investigates the cause with an AI agent, and asks a human operator to approve any fix. The AI never changes the network on its own.

---

## The problem

Telecom operations teams get flooded with alarms. Most are noise. Finding the real cause is slow, and the knowledge that would help sits in runbooks and old postmortems.

NetMind does four things about this:

1. It takes telemetry off the network without slowing the senders.
2. It turns raw readings into a small number of incidents.
3. It gathers evidence from telemetry, topology and runbooks, and proposes a cause.
4. It stops there and waits for an operator.

---

## What runs today

| Part | What the code does now |
|---|---|
| Ingestion | One producer (`data/synthetic/generator.py`) sends a batch per device every 2 seconds to Kafka. 8 topics, including a dead-letter topic |
| Detection | Two checks per reading: a z-score per metric against that metric's own learned limit, and the Isolation Forest score. Either one fires. The threshold and the limits are logged with the model, so the worker scores at the measured operating point. An incident needs 2 anomalous readings in a row |
| Model quality | Measured on a synthetic hold-out: precision 0.96, recall 0.98, F1 0.97, PR-AUC 0.99. CPU and packet-loss faults: 1.00 recall. Latency faults: 0.95. False alarms: 0.33% of normal readings, which is about 2 incidents a day at 4 devices after the 2-reading confirmation. The promotion gate passes |
| Storage | Every reading is written to `telemetry_samples`, one row per metric |
| Investigation | LangGraph workflow: planner → telemetry → topology → knowledge → aggregate → validate → recommend, or re-plan (max 2 extra passes), or escalate |
| Knowledge search | Qdrant, `all-MiniLM-L6-v2` embeddings, 500-character chunks with 50-character overlap, role filter inside the search |
| Approval | Recommendation only. An operator with the right role approves, rejects or escalates. Every action is recorded |
| Drift | Two-sample Kolmogorov-Smirnov test, current window (6 min) against the previous reference window (1 hour), needs 30 samples per window |

The incident row records which detector fired (`model_version`: `isolation_forest` or `threshold-fallback`), so a review can tell a model verdict from a rule match.

**Why per-metric scoring.** Isolation Forest averages path length over trees, and each tree inspects one randomly chosen feature. A fault that is extreme in only one feature still has a long average path. The first version of this detector measured packet-loss recall at 0.17 for that reason. Scoring each metric against its own limit fixes it without labels: 1.00 now.

**Read the numbers with care.** The data is synthetic and the faults are injected, so these scores describe the generator, not a real network. The busy-but-healthy rows and the overlapping fault ranges make the test less trivial than it was, but they are still not production traffic. Retrain on real data before quoting them.

---

## Architecture

```text
 Devices / generator
        │
        ▼
   Kafka (netmind.telemetry)
        │
        ▼
 Telemetry worker ──► PostgreSQL (telemetry_samples)
        │
        │ Isolation Forest score (rule fallback)
        ▼
   Incident row + Kafka (incident-events)
        │
        ▼
 Incident worker ──► LangGraph investigation
        │                 ├── telemetry tool
        │                 ├── topology tool
        │                 └── runbook search (Qdrant, role-filtered)
        ▼
   Recommendation (confidence, evidence)
        │
        ▼
   Operator approves in the dashboard  →  action recorded
```

The AI writes text only. No remediation is executed by the agent.

---

## Stack

| Layer | Technology |
|---|---|
| API | FastAPI, Python 3.11+, SQLAlchemy async, Alembic |
| Event bus | Apache Kafka (Zookeeper mode) |
| Database | PostgreSQL 16 |
| Cache and rate limits | Redis 7 |
| Vectors | Qdrant, `all-MiniLM-L6-v2` (384 dimensions, cosine) |
| Agent | LangGraph, Ollama with `llama3.2:3b`, temperature 0 |
| ML tracking | MLflow |
| UI | Next.js 16, React 19, Tailwind 4 |

---

## Quick start

### One command

```bash
cp .env.example .env     # set JWT_SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD
make demo
```

`make demo` starts the containers, waits for the API, seeds users, topology and runbooks, then starts both workers and the telemetry generator. The UI is at `http://localhost:3000` and the API docs at `http://localhost:8001/docs`. Stop the workers with `make demo-stop`.

### Manual steps

```bash
# 1. Environment
cp .env.example .env
openssl rand -hex 32     # use this as JWT_SECRET_KEY

# 2. Infrastructure (Postgres, Redis, Kafka, backend, MLflow, Ollama, Qdrant, frontend)
docker compose up -d

# 3. Model and data
docker exec -it netmind-ollama ollama pull llama3.2:3b
cd backend
python -m venv venv && source venv/bin/activate
pip install -e ".[ml,rag,agent]"
python scripts/seed_users.py       # admin@netmind.local / admin123
python scripts/seed_topology.py    # devices, interfaces, links
python scripts/seed_knowledge.py   # runbooks into Qdrant

# 4. Workers
python -m netmind.workers.telemetry_worker
python -m netmind.workers.incident_worker

# 5. Telemetry
python data/synthetic/generator.py
```

Change the seeded passwords before you show this to anyone.

### Ports

All host ports bind to 127.0.0.1.

| Service | Host port |
|---|---|
| Backend API | **8001** |
| Frontend | 3000 |
| PostgreSQL | 5432 |
| Redis | 6380 |
| Kafka | 9093 |
| MLflow | 5000 |
| Ollama | 11434 |
| Qdrant | 6334 |

Ollama runs on CPU by default so the stack starts anywhere. On a GPU host, add `gpus: all` to the `ollama` service.

---

## API

All data endpoints need a bearer token. Only `/health` and `/api/v1/auth/login` are public. Interactive docs are at `/docs` in development only.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/auth/login` | Get an access token, set the refresh cookie |
| POST | `/api/v1/auth/refresh` | Rotate the refresh cookie, get a new access token |
| POST | `/api/v1/auth/logout` | Clear the refresh cookie |
| GET | `/health`, `/api/v1/health` | Liveness and dependency status |
| GET | `/api/v1/incidents` | List incidents |
| GET | `/api/v1/incidents/{id}` | One incident |
| PATCH | `/api/v1/incidents/{id}` | Update an incident |
| POST | `/api/v1/incidents/{id}/action` | Approve, reject, escalate or resolve |
| GET | `/api/v1/incidents/{id}/root-cause` | Stored root-cause analysis |
| POST | `/api/v1/agent/investigate` | Run an investigation |
| GET | `/api/v1/network/devices` | Device list |
| GET | `/api/v1/network/devices/{id}` | Latest value per metric |
| GET | `/api/v1/network/devices/{id}/metrics` | Time series for charts |
| GET | `/api/v1/network/topology`, `/api/v1/topology` | Network graph |
| POST | `/api/v1/rag/ingest` | Add a document |
| POST | `/api/v1/rag/query` | Search runbooks |
| POST | `/api/v1/predictions/anomaly` | Score one reading |
| POST | `/api/v1/predictions/failure-risk` | Device failure risk |
| GET | `/api/v1/models/models` | Model registry and health |
| POST | `/api/v1/models/drift/run` | Run a drift check |

---

## UI pages

Dashboard, incidents, incident detail, devices, device detail, topology, predictions, knowledge base, model health, audit log, system health, settings, login, privacy and terms.

---

## Security

- **No default JWT secret.** The key comes from the environment. Placeholder or short keys stop the app in production.
- **Short access tokens, rotating refresh token.** The access token lives in memory for 30 minutes. The refresh token is HttpOnly, `SameSite=Lax`, scoped to the site, and rotates on every use. A refresh token is rejected as an access token.
- **Route guard.** Next.js middleware checks for the refresh cookie before a page renders, so a signed-out user goes straight to `/login`.
- **Role-based document access.** The role comes from the token, then the database. The filter runs inside the Qdrant search, so restricted text never reaches the model.
- **Authenticated data endpoints.** Read endpoints included.
- **Rate limiting.** Per client IP, `RATE_LIMIT_DEFAULT=100/minute`. Fails open if Redis is down. `RATE_LIMIT_AGENT` is defined but nothing reads it yet.
- **Security headers.** `nosniff`, `DENY` framing, referrer policy, HSTS outside development.
- **Audit trail.** Incident actions record the acting user.
- **Local inference.** Ollama runs in your environment, so network data does not leave it.

---

## Development

```bash
make help              # list targets
make demo              # full stack, seeded, with workers and telemetry
make demo-stop         # stop the workers and generator
make backend-test      # unit tests with coverage
make backend-lint      # ruff check and format check
make backend-typecheck # mypy, strict
make seed-topology     # seed devices, interfaces and links
make prune-telemetry   # delete samples older than 7 days
make db-migrate        # alembic upgrade head
make frontend-build    # Next.js production build
```

CI runs ruff, ruff format check, mypy, pytest, and the frontend lint, typecheck and build on every push.

Tests live in `backend/tests/unit` and `backend/tests/integration`. Helper scripts are in `backend/scripts`: `seed_users`, `seed_topology`, `seed_knowledge`, `train_model`, `train_baselines`, `pull_model`, `import_cisco_ie`, `evaluate_cisco_ie`, `e2e_scenario`, `security_test`, `prune_telemetry`, `locustfile`.

---

## Real device data (Cisco IE)

[cisco-ie/telemetry](https://github.com/cisco-ie/telemetry) (CDLA-Permissive-1.0) is real telemetry from a Cisco spine-leaf test network: 15 switches, sensor readings every 5 seconds, and injected faults with published times. Three files are used:

| Dataset | File | Faults |
|---|---|---|
| `baseline` | `0/baseline_no_anomaly.csv.gz` | none |
| `bgp` | `2/bgpclear.csv.zip` | BGP session clears, with node and start/end times |
| `portflap` | `4/portflaptypes.csv.gz` | port flaps, transceiver pulls, admin shut |

One CSV row is one sensor sample: `name` (sensor path), `time` (ns since epoch), `Producer` (device) and the metric columns. Only one metric column carries a value per row, so the importer turns each row into one NetMind reading and the normal telemetry path does the rest.

The full flow is four commands:

```bash
make import-cisco DATASET=portflap LIMIT=5000          # send readings to Kafka
make import-cisco DATASET=portflap LIMIT=5000 TO=db    # or write them to Postgres
make eda-cisco                                         # write docs/cisco_eda.md
make bench-cisco                                       # features, 60/20/20 split, overall scores
make train-cisco                                       # fit on the baseline hour
make eval-cisco                                        # test that saved model on the faults
```

Downloaded files are cached in `backend/data/cisco-ie/` (60 MB, gitignored). The importer also takes any CSV directly with `--csv`, and filters devices with `--devices`.

### What the data looks like

| Dataset | Rows | Span | Devices | Median gap |
|---|---|---|---|---|
| `baseline` | 976,821 | 2017-08-18, 60 min | 15 | 3 s |
| `bgp` | 743,514 | 2017-06-29, 50 min | 15 | 3 s |
| `portflap` | 1,000,000 scanned | 2017-09-01, 60 min | 15 | 4 s |

Most metric columns are empty in any one row, because a row carries one metric. Counters are heavy-tailed: `output-drops` has a median of 0 and a maximum of 3.8e9. Text columns such as `actual-line-state` sit next to numbers. Two things follow: parse with `float()` per cell and skip failures, and use median and MAD for scale, because one burst destroys the mean and the standard deviation.

The BGP clear shows as a single sharp jump in `deleted-routes-count` at the event start, then flat again. The label window lasts about three minutes. That gap is the main limit of a 10-second bucket model. Full tables and six plots: [`docs/cisco_eda.md`](docs/cisco_eda.md).

### Features, split and scores

`make bench-cisco` builds features, splits by time, tunes on validation, then scores the
held-out test part. Full tables: [`docs/cisco_model_results.md`](docs/cisco_model_results.md).
Raw numbers: `backend/models/cisco-ie/benchmark.json`.

**Features (31):** 15 raw signals, 7 `log1p` copies of the heavy-tailed counters, 7 deltas
from the previous bucket, bucket row count, and `link_down_ratio`. The z-score is capped
at 50; without the cap one near-flat feature reached 2e11 and broke every threshold.

**Captures:** four labelled files, 16 faults in the test part: the 2017 BGP clear, two
2-hour BGP clear runs from 2018, and the port-flap capture.

**Split:** by time over the whole capture. Normal buckets: first 40% train, next 20%
validation, last 40% test. Faults before the 60th percentile go to validation, later
faults to test, none to train.

**Validation:** pick the fusion (z, forest, or either) and the cutoff by validation PR-AUC
under a 5% false-alarm limit. All four captures choose the Isolation Forest at a 1%
target.

Bucket scores are low because a fault lasts seconds and a bucket lasts ten seconds. The
event scores fit the job.

| Capture | ROC-AUC | False alarms | Events hit | False alerts/hour | Delay |
|---|---|---|---|---|---|
| bgp | 0.708 | 1.34% | 3/5 | 0.7 | 1 s |
| bgp_app | 0.903 | 1.23% | 5/5 | 0.6 | 9 s |
| bgp_noapp | 0.958 | 0.95% | 3/5 | 0.7 | 15 s |
| portflap | 0.900 | 1.37% | 1/1 | 0.7 | — |
| **overall** | **0.715** | **1.16%** | **12/16** | **0.6** | **9 s** |

Overall event precision is 0.273: one alarm in four matches a fault. Most false alerts come
from normal traffic that looks like a route change. Event recall is 75%, and the median
delay is 9 seconds.

Port flaps are the weakest case: one test event is found, but no alert matched its window,
so event precision is zero. A 10-second mean hides a single short flap.

The separate `make eval-cisco` run still reports the baseline-hour model. It does not
transfer to a later session: the two are months apart and the model flags every bucket.
A saved baseline is not portable between sessions.

The next step is a per-sensor-series model, as the dataset's paper does, not more tuning of the device-level model.

## Known gaps

1. **The main detector is trained on synthetic data.** The scores in the model section describe the generator. The Cisco IE result below is the first test on real traffic; its recall is low.
2. **No CSRF token.** The refresh cookie uses `SameSite=Lax`, which blocks cross-site POSTs in current browsers. A token is the belt-and-braces next step.
3. **No retention by default.** `make prune-telemetry` exists, but nothing schedules it. Run it from cron or a Kubernetes CronJob.
4. **One row per sample.** `telemetry_samples` should become a TimescaleDB hypertable with a retention policy at production volume.
5. **No frontend unit tests.** The build and typecheck pass; behaviour is untested.
6. **The detector is only partly validated on real data.** On the Cisco IE BGP capture it reaches 0.59 precision and 0.54 recall at a 10% false-alarm rate (all 11 events hit). Port flaps are not detected (1 of 6 events). The model trained on the baseline hour does not transfer to a later session.

---

## License

MIT. See `LICENSE`.
