# Phase 5 — Backend Engineering & System Design

**You are here if:** you can't explain dependency injection, async vs threads, connection
pooling, or why your rate limiter doesn't work.

> **⚠️ Status update (2026-11-22):** the rate limiter **works now** — the Redis client is
> resolved lazily inside the middleware (the old code resolved it before `init_redis()`,
> swallowed the error and allowed everything), the limit is parsed from
> `RATE_LIMIT_DEFAULT`, health/docs are exempt and 429s carry `Retry-After`. The JWT secret
> is required from config with a production fail-closed check, `/predictions/*` requires
> authentication, and device detail no longer returns `random.uniform` metrics. Incident
> creation uses `flush()` + a single commit.
>
> The auth model, pooling parameters, dependency injection and endpoint inventory below are
> still accurate.

**Open these files:**

1. `backend/netmind/app.py` — the factory, lifespan, middleware order
2. `backend/netmind/api/middleware.py` — request IDs, structured logs, rate limit
3. `backend/netmind/api/dependencies.py` — DB session, JWT, RBAC dependencies
4. `backend/netmind/db/session.py` — engine, pool, session lifecycle
5. `backend/netmind/core/security.py` — bcrypt, JWT creation
6. `backend/netmind/api/v1/endpoints/incidents.py` — the richest endpoint set
7. `backend/netmind/api/v1/router.py` — URL assembly (watch the double prefixes)
8. `backend/netmind/db/migrations/versions/` — 5 Alembic revisions
9. `frontend/src/lib/api.ts` + `frontend/package.json` — the client contract

---

## 1. The request lifecycle (be able to narrate this)

```
HTTP → ProductionEngineeringMiddleware   (request id, rate limit, latency, JSON access log)
     → security-headers middleware       (nosniff, DENY, XSS, referrer, HSTS in prod)
     → CORS middleware                   (only settings.api_cors_origins)
     → router match /api/v1/...
     → dependency graph resolves: get_db_session (yields AsyncSession), get_current_user (JWT + DB lookup)
     → endpoint coroutine runs await statements
     → response → dependency teardown: commit on success / rollback on exception / close
     → middleware writes headers + log line → client
```

**Starlette middleware ordering gotcha:** `add_middleware` **prepends**, so the last one added
runs *first*. `app.py` adds CORS, then a `@app.middleware("http")` security-header function,
then `ProductionEngineeringMiddleware` — so at runtime the production middleware is outermost.
Saying this unprompted signals you've actually read the framework.

---

## 2. App factory + lifespan (why it's built this way)

`create_app()` returns a configured `FastAPI`. `main.py` does `app = create_app()` for uvicorn.

- **Factory over module-level app:** tests can build isolated instances; `conftest.py` does
  exactly that.
- **`lifespan` asynccontextmanager:** startup runs `init_db()`, then tries the Kafka producer,
  then Redis — **both wrapped in try/except with a warning**. So a missing broker degrades the
  app instead of crashing it. Shutdown closes Redis, Kafka, then disposes the engine.
- **Docs disabled in production:** `docs_url`/`openapi_url` are `None` unless
  `app_env == "development"`. A real deployment hardening detail.
- **Settings are cached:** `get_settings()` is `@lru_cache(maxsize=1)`, so env is parsed once
  per process. Tests call `get_settings.cache_clear()` in an autouse fixture.
- **Secrets typed as `SecretStr` and required (`Field(default=...)`)** — pydantic-settings fails
  fast if `POSTGRES_PASSWORD` is absent.

---

## 3. Async, properly explained

FastAPI endpoints are `async def`; SQLAlchemy runs on `asyncpg` via `create_async_engine`.
One event loop handles many in-flight requests; when a handler `await`s a DB query, the loop
runs other requests. That's the whole point: **I/O concurrency without a thread per request.**

The rules you must be able to state:

- **Never block the loop.** A synchronous CPU-bound or `requests` call inside `async def` stalls
  *everything*. Examples of this exact violation in the repo:
  `POST /api/v1/agent/investigate` calls `graph.invoke` (sync) inside an async handler, and
  `rag/ingest.py` runs `SentenceTransformer.encode` synchronously inside an async endpoint.
  Fix: `await run_in_threadpool(...)` or make it a background job.
- **`asyncpg` is a different driver**, not a wrapper around psycopg2. `psycopg2` is present only
  for Alembic's *sync* migrations (`sync_dsn`).
- **One session per request**, injected as a dependency — the same session is shared by every
  dependency in that request, so the JWT user lookup and the endpoint write are consistent.

---

## 4. Connection pooling (real numbers, and what they mean)

```python
create_async_engine(dsn, pool_size=10, max_overflow=20, pool_timeout=30, pool_recycle=1800, pool_pre_ping=True)
```

| Parameter | Value | Meaning |
|---|---|---|
| `pool_size` | 10 | persistent connections kept open |
| `max_overflow` | 20 | extra connections allowed under burst → 30 max |
| `pool_timeout` | 30 s | how long a request waits for a free connection before erroring |
| `pool_recycle` | 1800 s | reconnect every 30 min (beats idle TCP timeouts / PgBouncer limits) |
| `pool_pre_ping` | True | cheap liveness check before use, so a dead connection is replaced instead of erroring |

**Why 10/20 and not 100?** Postgres forks a process per connection; each costs memory. 30 is
already generous for one API container. The real scaling lever is fewer, longer-lived
connections (PgBouncer) plus more app replicas — not a bigger pool on each replica, since N
replicas × pool_size is what actually hits the server.

**"Your pool is exhausted — what happens?"** Requests wait up to 30s, then raise. Under a storm
that becomes a 500 storm, which is precisely why ingestion goes through Kafka (phase 1) instead
of writing directly.

**Session config:** `expire_on_commit=False` (objects stay usable after commit — important
because endpoints `refresh()` and return ORM objects), `autoflush=False`, `autocommit=False`.
`get_db_session` commits on clean exit, rolls back on exception, always closes.

⚠️ **Double-commit:** endpoints also call `await db.commit()` explicitly, and the dependency
commits again. Harmless (the second is a no-op) but worth naming as sloppiness.

---

## 5. Migrations

Alembic, 5 revisions, chained:

| Revision | Adds |
|---|---|
| `0001_initial` | `audit_log`, `users` |
| `20260930_1626_8c6c8763bec5` | `incidents` |
| `20260930_2117_2a2454b62433` | topology: `regions`, `devices`, `interfaces`, `links`, `services` |
| `20261001_1445_a4f2ac7265b3` | phase-5 incident fields |
| `20261001_1640_0971bfc6ff15` | auth fields |

Each has a real `downgrade()`, which is the mark of a migration you can actually roll back.
`env.py` reads `Base.metadata` for autogenerate, and migrations are hand-reviewed rather than
blindly autogenerated.

**"Why not `create_all()`?"** Because schema changes must be ordered, reviewable, reversible,
and applied identically in every environment. `create_all` gives you no history and no downgrade.

---

## 6. AuthN & AuthZ — precisely what exists

**AuthN (`/api/v1/auth/login`, form-encoded `username`/`password`):** look up `User` by email,
`bcrypt.checkpw`, then `create_access_token(subject=user.email, expires_delta=30min)` — HS256,
claims `{exp, sub}`. There is **no** register endpoint (users come from `seed_users.py`), no
refresh endpoint, and no revocation.

**AuthZ (`dependencies.py`):**

```
get_current_user        → decode JWT, require sub, SELECT user by email, 401 on any failure
get_current_active_user → + is_active
get_admin_user          → role == ADMIN
get_network_engineer_user → role in {ADMIN, NETWORK ENGINEER}
get_ml_engineer_user     → role in {ADMIN, ML ENGINEER}
get_current_operator_user → role in {OPERATOR, ENGINEER, ADMIN, NETWORK ENGINEER, ML ENGINEER}
```

Applied to: `PATCH /incidents/{id}` and `POST /incidents/{id}/action`. **Most other endpoints are
open** — including `/predictions/*`, `/rag/*`, `/agent/*`, `/network/*`, `GET /incidents`.

**Volunteer these three weaknesses — they're the standard probes:**

1. **A DB round-trip per authenticated request** (user lookup by email). Fix: cache the user in
   Redis by `sub`, or put role in the token and accept the staleness trade-off.
2. **Insecure default secret** — `os.getenv("JWT_SECRET_KEY", "super-secret-key-change-in-production")`.
   Must fail closed.
3. **`sub` is the email, not the user id.** Emails change; IDs don't. And no `jti`/revocation
   list, so a token can't be invalidated before expiry.
4. Frontend stores the JWT in `localStorage` (`netmind_token`) — XSS-exfiltratable. HttpOnly
   cookie + CSRF protection is the fix.

**"Why JWT and not sessions?"** Stateless verification, no shared session store for horizontal
scale, and it fits an API-first backend. **"Cost?"** Revocation is hard — you need a denylist or
short expiry plus refresh, and I have neither.

---

## 7. Middleware — and the bug that will be found

```python
key = f"rate_limit:{client_ip}:{int(time.time() / 60)}"
count = await self.redis.incr(key)
if count == 1: await self.redis.expire(key, 60)
return count <= 100
```

Fixed window, per IP, 100/min, `INCR` + `EXPIRE` on first hit (atomic enough because `INCR` is
atomic; the `EXPIRE` race can leave a key with no TTL in rare interleavings — the classic fix is
a Lua script or `SET key 0 EX 60 NX` then `INCR`).

**The bug that was here — tell it as a story, it's a good one:** `create_app()` used to call
`get_redis_client()` **before** the lifespan had run `init_redis()`. `get_redis_client` raises
`RuntimeError("Redis pool not initialized")`, the error was caught and logged, `redis_client=None`
was passed to the middleware, and `check_rate_limit` then returned `True` unconditionally — so
the limiter existed, was tested, and was **never active**. A control that fails silently is worse
than no control, because you believe you have it.

Say: "It's enforced now. The fix was resolving the client lazily per request instead of at
construction time; the limit is parsed from `RATE_LIMIT_DEFAULT` instead of a hardcoded 100,
health and docs are exempt, and a 429 carries `Retry-After`. It still fails **open** on Redis
errors, deliberately — availability over enforcement for a demo API — and I'd flip that for auth
endpoints."

**The follow-up you should invite:** "how would you catch this in CI?" Answer: a test that
asserts the limiter returns 429 after N requests with a fake Redis, which is cheap and would have
failed immediately.

**The rest of the middleware is genuinely good** and you should claim it:

- `X-Request-ID` accepted from the client or generated (`uuid4`), `X-Correlation-ID` defaults to
  it, both echoed back in response headers. That's how you trace one request across services.
- Latency measured in `finally` (so failures are timed too) and every request emits one JSON log
  line: `request_id, correlation_id, method, path, status_code, latency_ms, client_ip, type="access_log"` —
  `logger.error` for ≥400, `info` otherwise. Structured, parseable, no PII.

---

## 8. Error handling & contracts

- Custom `NetMindError` + handlers registered for `NetMindError`, `PydanticValidationError`, and
  a catch-all `Exception`.
- Validation failures → 422 with field detail; unknown incident → 404; duplicate
  `correlation_id` → **409 Conflict**; bad credentials → 401 with `WWW-Authenticate: Bearer`.
- Pydantic schemas are the contract: `IncidentCreate`/`IncidentUpdate`/`IncidentResponse`,
  `PredictionRequest`/`PredictionResponse`, `AnomalyResponse`. `IncidentResponse` sets
  `from_attributes = True` so ORM objects serialise directly.
- `IncidentStatus` is a `str` Enum → JSON-friendly, and a DB-level `Enum`.

**Known contract issues to name:** `update_incident` uses `incident_update.dict()` (Pydantic v1
style; v2 is `model_dump`); `IncidentUpdate` allows arbitrary status strings via the enum so
invalid transitions aren't blocked (you can jump `DETECTED → RESOLVED`, which skips investigation).

---

## 9. API surface (know the prefixes)

`router.py` mounts each router with a prefix, and some routers declare their own prefix again —
which is why one endpoint is `/api/v1/models/models` (prefix `/api/v1/models` + route `/models`).
That's a wart; mention it because a reviewer will notice.

| Area | Endpoints |
|---|---|
| health | `GET /health`, `GET /api/v1/health` (dependencies probed) |
| auth | `POST /api/v1/auth/login` |
| incidents | `POST|GET /api/v1/incidents`, `GET|PATCH /api/v1/incidents/{id}`, `POST /{id}/action`, `GET /{id}/root-cause` |
| predictions | `POST /api/v1/predictions/anomaly`, `/failure-risk` |
| network | `GET /api/v1/network/topology`, `/devices`, `/devices/{id}` |
| topology | `GET /api/v1/topology` (nodes+links for the graph) |
| rag | `POST /api/v1/rag/ingest`, `/query` |
| agent | `POST /api/v1/agent/investigate` |
| models | `GET /api/v1/models/models` |

**`GET /api/v1/network/devices/{id}` — the metric story is now real:** metrics come from the
latest persisted row per metric in `telemetry_samples`, with `source: "telemetry_samples"` and
`data_available` in the response, and `GET /devices/{id}/metrics?metric=...&minutes=60` serves a
time series for charts. Say: "Device metrics are recorded history, not simulated per request —
the worker writes every observation before it evaluates the rule, and the endpoint returns
`data_available: false` when nothing has been recorded." The gap left to name: no retention
policy and one INSERT per sample, so it's demo-scale storage.

---

## 10. Frontend, honestly

Next.js 16 App Router, React 19, Tailwind v4, `react-force-graph-2d` for the topology canvas.
Server components for pages, one client component for the investigation chat.
`lib/api.ts` defines `fetchApi<T>` with a typed `ApiError` and defaults to
`http://localhost:8000`, while `InvestigationAssistant.tsx` hardcodes
`http://localhost:8001/api/v1/rag/query` — two bases, and `api.ts` only exposes `health`.

**Say:** "The frontend was built last and is the weakest layer. The pages that matter — topology
and the investigation chat — call real endpoints, but with hardcoded bases and hardcoded roles.
Predictions and system-health pages are static. Unifying on a typed client with one base URL
from env is the cleanup."

---

## 11. Q&A with follow-ups

### Q1. "Walk me through one request, top to bottom."

**Answer.** `POST /api/v1/incidents` → production middleware assigns a request id and checks the
rate limit → CORS → route match → `get_db_session` opens an `AsyncSession` from the pool → the
handler checks `correlation_id` for an existing incident (returns it if found), inserts the
incident, inserts four `IncidentAudit` rows, sets `INVESTIGATING`, commits, schedules
`publish_incident_event` as a background task, then re-queries with `selectinload(audit_trail)`
and returns 201. The dependency commits again (no-op), closes the session, and the middleware
writes `X-Request-ID` and one JSON access log.

**Follow-up: "Why `selectinload`?"** "It's a second `IN` query per relationship instead of a
join-with-multiplication, which avoids the cartesian blow-up you get from joined eager loading of
a collection — and it produces exactly 2 queries here instead of N+1."

### Q2. "Where does a transaction boundary live?"

**Answer.** Two places: the per-request dependency (commit on success, rollback on exception) and
explicit `db.commit()` calls in handlers that need a partial state visible before continuing.
That duplication is sloppy but not unsafe. The correct design is one boundary — the dependency —
with `flush()` inside handlers that need an id early.

**Follow-up: "Why does `create_incident` commit twice?"** "It commits the incident to get its
generated id needed for the audit rows' FK, then commits again after adding audits and changing
status. `flush()` would get the id without ending the transaction, so the whole thing could be
one atomic commit. As written, a crash in between leaves an incident with no audit trail."

### Q3. "How do you stop two workers creating the same incident?"

**Answer.** A unique index on `incidents.correlation_id`, plus a pre-insert `SELECT` in
`create_incident` for the API path and an `IntegrityError` catch in the worker path. The index is
what guarantees it; the `SELECT` is an optimisation that races.

**Follow-up: "Isn't check-then-act racy?"** "Yes — the `SELECT` can pass for two concurrent
requests. The constraint is the real guard, and I catch `IntegrityError` and return 409. That's
why the DB constraint matters more than the application check."

### Q4. "Why is the event publish a `BackgroundTask`?"

**Answer.** So the HTTP response isn't gated on the broker. Cost: if the process dies after the
response but before the task runs, the event is lost while the incident exists. A transactional
outbox is the correct pattern — write the event in the same transaction, publish from a relay.

### Q5. "How does the health endpoint work?"

**Answer.** `GET /health` is unversioned (orchestrators depend on it) and returns status,
version, environment, uptime, plus per-dependency status/latency for Postgres and Redis. It's
what the Docker healthcheck and the K8s probes call. **"Does it fail if Postgres is down?"** It
reports `degraded` with the dependency marked unavailable rather than 500 — so the container
doesn't restart-loop on a downstream outage.

### Q6. "How would you make this multi-tenant / 10× load?"

**Answer.** Tenant: add `tenant_id` to incidents, topology, documents; put it in the JWT; and add
it as a Qdrant payload filter condition — the same pre-filter mechanism as roles. Load: read
replicas for list endpoints, PgBouncer in front of Postgres, stop writing telemetry to Postgres
at all, and move the agent to a queue-driven worker pool (it already is) with concurrency capped
per model instance.

### Q7. "What's the worst bug in this codebase?"

**Answer.** The rate limiter silently doing nothing (initialisation ordering) and the agent's
validator failing open. Both are availability/safety instead of correctness, which is why they
matter — a bug that makes the system look protected when it isn't is worse than a crash.

---

## 12. Traps

| Don't say | Reality |
|---|---|
| "Rate limiting is active" | Fails open due to init ordering |
| "All endpoints require auth" | Only 2 incident routes do |
| "We use refresh tokens" | Setting exists, endpoint doesn't |
| "slowapi enforces limits" | Declared, unused |
| "Device metrics come from a TSDB" | `random.uniform` per request |
| "Everything is one transaction" | Double commits; incident insert can persist without audits |
| "Next.js 14" | Next 16.3.7 |

---

## 13. Whiteboard script (60 seconds)

1. Draw the middleware stack as nested boxes, note "last added runs first".
2. Draw `Request → Dependency(get_db_session) → handler → commit/rollback → close`.
3. Say the pool numbers (10+20, 30s, recycle 1800, pre_ping) and why not 100.
4. Say "JWT HS256, sub=email, 30min, RBAC via dependencies, most read routes still open."
5. Volunteer the limiter bug in one sentence.

---

## 14. Self-check

- [ ] Name the pool parameters and one consequence of each.
- [ ] Explain dependency injection, the two yield semantics (setup/teardown), and why the same
      session is shared across dependencies.
- [ ] State which endpoints require auth.
- [ ] Explain the rate-limit bug and its fix without notes.
- [ ] Explain why `selectinload` and when `joinedload` would be wrong.
- [ ] Say the difference between `flush()` and `commit()` with a concrete example from this repo.
