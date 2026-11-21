# Phase 1 — Infrastructure, Streaming & Incident Creation

**You are here if:** you can't explain why there's a Kafka in this project, or what actually
turns a metric into an incident.

> **⚠️ Status update (2026-11-22):** the worker now normalises both producer schemas
> (`metrics.cpu_usage_percent` **and** `metric_name/metric_value`), so the simulator module
> also drives detection. Kafka publishing retries with backoff and reports failure, and
> exhausted consumer messages are published to `netmind.dlq`. Incident events are now
> serialised correctly (they were bytes passed to a JSON serialiser and silently failed).
> Everything below about *why* Kafka, partitioning and dedup still holds.

**Open these files (in this order):**

1. `docker-compose.yml` — the whole runtime in one file
2. `backend/netmind/core/config.py` — `KafkaSettings` (topics, bootstrap)
3. `data/synthetic/generator.py` — the producer that actually feeds the worker
4. `backend/netmind/core/kafka.py` — reusable producer + consumer base class
5. `backend/netmind/workers/telemetry_worker.py` — the real detection + incident creation
6. `backend/seed_topology.py` — the 4 devices everything refers to
7. `configs/kafka-topics.yml`, `docs/kafka.md` — intended config (not all applied)

---

## 1. Plain English: what this phase does

There are network devices. They emit numbers (CPU %, memory %, temperature, and per-interface
latency / packet loss / throughput). A monitoring system has to notice when those numbers go
wrong and open a ticket — an **incident** — without a human watching dashboards.

NetMind splits that job in two:

- **A producer** invents telemetry (no real routers here — this is a simulator).
- **A broker (Kafka)** holds the stream so the producer and the analyser never have to be
  online at the same time, and never have to run at the same speed.
- **A consumer worker** reads the stream, applies a rule, and writes an incident.

The reason to use a broker instead of "simulator POSTs to FastAPI which INSERTs into Postgres"
is **backpressure**. A database has a bounded connection pool (here: 10 + 20 overflow). During
a storm, direct writes queue, time out, and take the monitoring down exactly when it's needed.
Kafka absorbs the burst on disk; the worker drains it at its own pace.

That is the *entire* justification. Say only that.

---

## 2. What the code actually runs (verified)

### Services (`docker-compose.yml`)

| Service | Image | Host port → container | Role |
|---|---|---|---|
| postgres | `postgres:16-alpine` | `127.0.0.1:5432` | incidents, topology, users, audit, predictions |
| redis | `redis:7-alpine` | `127.0.0.1:6380 → 6379` | rate limit counters, idempotency keys |
| zookeeper | `confluentinc/cp-zookeeper:7.7.0` | — | Kafka coordination (old-style, not KRaft) |
| kafka | `confluentinc/cp-kafka:7.7.0` | `127.0.0.1:9093 → 9093` | the event bus |
| backend | built from `backend/Dockerfile` | `127.0.0.1:8001 → 8000` | FastAPI |
| mlflow | `ghcr.io/mlflow/mlflow:v2.16.0` | `127.0.0.1:5000` | tracking, sqlite backend store |
| qdrant | `qdrant/qdrant:latest` | `127.0.0.1:6334 → 6333` | vectors |
| ollama | `ollama/ollama:latest` | `127.0.0.1:11434` | local LLM, `gpus: all` |

Two facts worth memorising because they cause most of the "why doesn't it work" questions:

- **Every port is bound to `127.0.0.1`** — deliberate, so a laptop on a café Wi-Fi isn't
  exposing a database.
- **Kafka advertises two listeners**: `PLAINTEXT://kafka:9092` for containers and
  `PLAINTEXT_HOST://localhost:9093` for processes on the host. This is why the workers
  hardcode `localhost:9093` while the backend inside Docker uses `kafka:9092`. It's the
  single most common confusion in this repo, and being able to explain it is a small win.

### Kafka topics

`KafkaSettings` declares six: `netmind.telemetry`, `netmind.alarms`, `netmind.topology`,
`netmind.config_changes`, `netmind.anomalies`, `netmind.incidents`.

**Only two are used in the running system:** `netmind.telemetry` (producer → worker) and
`incident-events` (worker → agent worker). `incident-events` is **not** in `all_topics` —
it's a literal string in the code. Volunteer this: "the topic inventory in settings is
aspirational; the live path uses telemetry and incident-events."

Broker config that matters: `KAFKA_LOG_RETENTION_HOURS: 24`, replication factor 1,
`KAFKA_AUTO_CREATE_TOPICS_ENABLE: "true"` (so `incident-events` exists without an init script),
single partition per topic by default.

### The producer — and the trap

There are **two** producers and they do not agree on schema:

**`data/synthetic/generator.py`** (the one the README tells you to run) emits:

```python
{
  "device_id": "router-core-01",
  "timestamp": "2026-11-15T10:00:00+00:00",
  "metrics": {
    "cpu_usage_percent": 92.4,
    "memory_usage_percent": 55.1,
    "temperature_celsius": 44.0,
    "active_connections": 1203
  }
}
```

with a **5% chance** per device per tick of replacing CPU with `uniform(85, 99)` — the
"anomaly". Emits every **2 seconds** for 4 devices, no partition key.

**`backend/netmind/simulator/generator.py`** emits single-metric `TelemetryEvent` objects:

```python
{"timestamp": ..., "device_id": ..., "interface_id": ..., "metric_name": "cpu_utilization", "metric_value": 71.2}
```

keyed by `device.id`, every **5 seconds**, with an in-memory `active_failures` list that can
inject `cpu_saturation`, `latency_degradation`, `packet_loss_spike`, `device_failure`,
`interface_degradation`.

The worker reads `payload.get("metrics", {}).get("cpu_usage_percent", 0.0)`. **The second
producer's messages therefore evaluate to 0.0 and never fire.** If asked "walk me through a
message end to end", walk the **first** one, and if asked about the simulator module, say:
"that's the richer simulator with failure injection; it emits a different, single-metric
schema, so it's used for the topology/latency story rather than the CPU rule." Do not claim
both feed the same detector.

### The consumer worker

```python
consumer = AIOKafkaConsumer(
    "netmind.telemetry",
    bootstrap_servers="localhost:9093",
    group_id="telemetry-worker-group",
    auto_offset_reset="latest",
)
```

Then, per message:

```python
cpu = payload.get("metrics", {}).get("cpu_usage_percent", 0.0)
if cpu > 80.0:
    correlation_id = f"high-cpu-{device_id}-{payload.get('timestamp')[:16]}"
    incident = Incident(
        entity_id=device_id,
        title=f"High CPU Usage Detected on {device_id}",
        status=IncidentStatus.DETECTED,
        severity="CRITICAL" if cpu > 95.0 else "HIGH",
        confidence=0.95,
        features=payload.get("metrics"),
        correlation_id=correlation_id,
    )
```

then commits, and publishes `{"action": "created", "incident_id": ...}` to `incident-events`.
On any DB error it rolls back and logs at DEBUG "Incident already exists".

### The reusable consumer base class (`core/kafka.py`)

`KafkaConsumerService` is a *better* consumer that the workers do not use. It has:

- `enable_auto_commit=False` → at-least-once, offset committed only after success
- malformed JSON → log + commit + skip
- idempotency: `redis.setnx(f"kafka_processed:{message_id}", "1")`, then `expire(..., 604800)`
  (7 days)
- retries: `max_retries = 3`, `await asyncio.sleep(2 ** attempt)` → 1s, 2s
- DLQ: a comment where the publish would go

**Interview gold:** you have designed idempotency twice, at two layers, and can say which one
is load-bearing. The Postgres unique constraint is the one that actually protects you; Redis
SETNX in the base class is the pattern you'd standardise on.

### Topology (the data model)

`backend/seed_topology.py` seeds 2 regions (NYC, LDN), 4 devices, 6 interfaces, 3 links,
with fixed IDs: `router-core-01` (`10.0.1.254`), `switch-access-01`, `router-core-02`,
`fw-edge-01`. Links carry `capacity_mbps` and `latency_ms`, e.g. the NYC↔LDN WAN is
10000 Mbps / 85.5 ms.

Modelled relationally (not in a graph DB) because nodes/edges need FK integrity with
incidents and audit rows, and joins are trivial at this size. Say: "at carrier scale I'd
move traversal to a graph store or precompute blast radius; at 4 devices, Postgres is
correct and simpler."

---

## 3. Concepts you must be able to define in one line

| Term | One-line definition |
|---|---|
| Topic | A named, append-only, partitioned log. |
| Partition | An ordered sub-log; ordering is guaranteed **within** a partition only. |
| Offset | A consumer's position in a partition; committing it = "I've processed up to here". |
| Consumer group | Consumers sharing a group split partitions; each partition goes to exactly one member. |
| Partition key | The value hashed to select a partition — same key ⇒ same partition ⇒ same order. |
| At-least-once | A crash before commit ⇒ the message is redelivered ⇒ possible duplicates. |
| At-most-once | Commit before processing ⇒ a crash loses the message. |
| Idempotency | Processing the same event twice produces the same end state. |
| Backpressure | A slow consumer doesn't force the producer to slow down; the log buffers. |
| `auto_offset_reset` | Where to start when there's no committed offset: `latest` (new only) or `earliest`. |

---

## 4. Interview Q&A with follow-ups

### Q1. Why Kafka rather than writing straight to Postgres?

**Answer.** Bursts. The DB pool is bounded (10 connections, 20 overflow, 30s timeout), so a
storm saturates it and the monitoring dies. Kafka is an on-disk buffer with 24h retention, so
the producer never blocks on the consumer's speed. It also lets me add a second consumer
later (e.g. an archival writer) without touching the producer.

**Follow-up: "You have 4 devices. Isn't Kafka overkill?"**
"Yes, for 4 simulated devices, a queue table would do. I chose Kafka because the problem I'm
modelling is burst ingestion, and I wanted the failure modes of a real log — replay, consumer
groups, offset management — in the design rather than in a slide."

**Follow-up: "What do you lose with Kafka?"**
"Operational weight and ordering guarantees I might expect for free. I get ordering per
partition only, so anyone who later partitions by something other than `device_id` silently
loses per-device ordering. Plus I now own a broker, a ZooKeeper, and offset hygiene."

### Q2. How do you guarantee no duplicate incidents when a message is redelivered?

**Answer.** Two mechanisms exist; one is load-bearing. The `correlation_id` is deterministic —
`high-cpu-{device_id}-{timestamp[:16]}` — and it's declared `unique=True, index=True` on the
`incidents` table. A redelivered message inside the same minute computes the same string, the
INSERT violates the constraint, `session.rollback()` runs, and the message is still committed,
so it's dropped, not retried forever. Separately, `KafkaConsumerService` does Redis
`SETNX` with a 7-day TTL before processing.

**Follow-up: "So your dedup window is 60 seconds?"**
"Yes — `[:16]` truncates the ISO timestamp to `YYYY-MM-DDTHH:MM`. That's a deliberate
trade-off: one incident per device per minute, so a sustained 5-minute CPU problem is one
incident, not 150. It also means a genuine second spike 40 seconds later is suppressed. For
production I'd make the bucket configurable and inspect the actual alert volume."

**Follow-up: "Why is the Redis check not enough on its own?"**
"`SETNX` marks the key *before* the work succeeds. If the worker dies between SETNX and the
commit, the key exists but no incident does, and a retry is dropped. It's a
process-crash-safety gap. The Postgres constraint is authoritative because it's in the same
transaction as the write."

**Follow-up: "What if the same physical fault hits two devices?"**
"They're separate incidents with separate keys. Correlation across devices — 'these 6 alarms
are one fibre cut' — is not implemented; the `candidate_root_causes` field is where it would
land."

### Q3. Why key by `device_id`?

**Answer.** Kafka hashes the key to pick a partition, so all samples for a device land in one
partition in order. That matters the day the rule becomes windowed ("3 consecutive samples
above 80%") — one consumer sees the whole sequence, no cross-partition coordination.

**Follow-up: "Then why is there no key in the producer?"**
"Correct — `data/synthetic/generator.py` calls `send_and_wait(topic, payload)` with no key,
so with multiple partitions those messages would round-robin and a device's samples could
interleave across partitions. Today there's effectively one partition, so it works, but it's
a latent bug. `NetworkSimulator` does pass `key=device.id`; the standalone script doesn't."

**Follow-up: "What breaks at 12 partitions?"**
"Per-device ordering. And hot partitions: a chatty device pins one consumer. I'd fix it by
keying and sizing partitions to consumer count, or accepting out-of-order and making the
rule time-windowed on timestamp instead of position."

### Q4. What happens when Kafka is down?

**Answer.** Two paths. The producer's `publish_event` catches the exception and logs
`[RECOVERY] Kafka unreachable. Event dropped or routed to DLQ` — it's **dropped**; the DLQ is
a comment, not a topic. The API's `publish_incident_event` wraps `send_and_wait` in a bare
`except: pass`, so the HTTP request still returns 201. The API itself stays up because startup
wraps the producer connect in try/except and only warns.

**Follow-up: "So you silently lose telemetry?"**
"Yes, and that's the weakest part of my reliability story. The correct fix is a local
spool — SQLite or a disk queue — with bounded size and replay on reconnect, or making
`publish_event` retry with tenacity before giving up. Right now I fail open and log loudly."

**Follow-up: "Should the API return 201 if the event wasn't published?"**
"It depends on the contract. If the incident row is the source of truth, 201 is right and the
event is best-effort. If downstream investigation is mandatory, I should use a transactional
outbox — write the event row in the same transaction as the incident, and a relay publishes
it. That's the change I'd make."

### Q5. At-least-once vs exactly-once — where are you?

**Answer.** At-least-once. `enable_auto_commit=False` in the base class; commit after
successful processing. The worker commits after the insert. The producer sets
`enable_idempotence=True` and `acks="all"`, which prevents *producer-side* duplicates from
retries, but doesn't make the end-to-end pipeline exactly-once. Duplicates are handled by the
unique `correlation_id`.

**Follow-up: "Does `enable_idempotence=True` mean exactly-once?"**
"No. It deduplicates retries from one producer session using a producer ID and sequence
numbers. It doesn't survive a producer restart, and it says nothing about consumer-side
duplicates. True exactly-once needs transactional produce+consume, which I don't use."

### Q6. `auto_offset_reset` — you use both values. Why?

**Answer.** `latest` on `telemetry-worker-group` (only care about fresh data — old metrics are
stale) and `earliest` on `incident-worker-group-v2` (never lose an incident event, because an
un-investigated incident is a real operational debt).

**Follow-up: "What's the risk of `earliest`?"**
"On a fresh group with a long-retained topic, you replay the backlog — a thundering herd of
investigations, each of which calls an LLM. I'd cap it with a max-poll or filter by
`created_at`. It's also why the group name has a `-v2`: bumping the name resets the offsets,
which is a crude but effective way to re-run the pipeline."

### Q7. How would you scale ingestion 100×?

**Answer.** Three separate ceilings, in order: partitions (parallelism), consumer CPU, and
Postgres write rate. Concretely: increase partitions to match consumers, key by `device_id`,
run N worker replicas in the same group, batch inserts with `insert().values()` instead of
per-row adds, and stop persisting raw telemetry at all — metrics belong in a TSDB (Timescale
or ClickHouse), with Postgres holding only incidents and topology. Also drop the per-incident
`features` JSON payload once it's large.

**Follow-up: "Where does it fail first?"**
"Postgres, on the incident INSERT, because each one is a separate transaction with a unique
index update. It's also the thing I'd shard last, since incidents are low volume — the real
write amplification is that I insert telemetry-derived JSON into the incident row."

### Q8. Why does the topology live in Postgres and what's the graph question?

**Answer.** Devices, interfaces, links form a graph, but the queries I actually run are
"give me devices with interfaces and region" — a join, not a traversal. FK integrity with
incidents matters more than traversal speed at this size. `Link` connects
`source_interface_id → target_interface_id`, so paths are computable with a recursive CTE.

**Follow-up: "Show me blast radius."**
"It isn't implemented. `GET /api/v1/incidents/{id}/root-cause` returns heuristic candidates
and mentions "neighbouring node anomaly", but no traversal happens. The honest answer is that
a recursive CTE over `links` is the next step, and at scale that's a graph DB or a
precomputed adjacency service."

### Q9. Why is the simulator's failure injection interesting?

**Answer.** `NetworkSimulator.inject_failure(type, device_id, duration)` appends to an
in-memory list with an `end_time`, and metric generation adds a per-type impact — e.g.
`cpu_saturation` adds +70 to a ~25% base (landing near 95%), `device_failure` makes the device
stop emitting entirely, `latency_degradation` adds +100 ms and reduces throughput. Expired
failures are filtered at the top of the loop.

**Follow-up: "Why does a dead device emit nothing instead of zeros?"**
"Because zeros would look like a healthy idle device and mask the outage. Silence is the
signal — which in a real NOC means you need a *missing data* alarm, and I don't have one.
That's a real gap: absence of telemetry is currently indistinguishable from a working device."

---

## 5. Traps — never say these

| Don't say | Because |
|---|---|
| "The worker runs Isolation Forest" | It's `cpu > 80.0` |
| "All six topics are in use" | Two are |
| "Both simulators feed the pipeline" | Schemas differ; only `data/synthetic/generator.py` matches the consumer |
| "Failed messages go to a DLQ" | The publish is a comment |
| "Exactly-once processing" | At-least-once + dedup |
| "We use `KafkaConsumerService` in production" | No worker imports it |
| "Metrics are in a TimescaleDB hypertable" | They're in plain Postgres (`telemetry_samples`); no hypertable, no retention policy |
| "We batch telemetry writes" | One INSERT per sample per metric |

---

## 6. Whiteboard script (60 seconds, say it in this order)

1. Draw 4 boxes: **Simulator → Kafka → Worker → Postgres**.
2. "Simulator emits `{device_id, timestamp, metrics:{cpu_usage_percent}}` every 2s for 4 devices,
   injecting a >85% spike 5% of the time."
3. "Kafka topic `netmind.telemetry`, 24h retention. Key should be `device_id` for per-device
   ordering — the standalone script doesn't set it, the simulator module does."
4. "Worker consumes in group `telemetry-worker-group` from `latest`, evaluates `cpu > 80`,
   writes an incident with status DETECTED and a unique `correlation_id` bucketed to the minute."
5. "On commit it publishes to `incident-events`, which triggers the agent worker."
6. "Duplicates are killed by the unique correlation_id, not by the offset commit."

---

## 7. Self-check — you're done when you can answer these with the file closed

- [ ] Name the four real containers you need for ingestion (postgres, redis, kafka, zookeeper)
      and the one you don't (mlflow/qdrant/ollama are for other phases).
- [ ] Explain why `kafka:9092` and `localhost:9093` are both correct.
- [ ] State the threshold, the CRITICAL threshold, and the dedup bucket.
- [ ] Explain what happens on `IntegrityError` and why the message is still committed.
- [ ] Explain why the producer has no key and why that's a latent bug.
- [ ] Give one honest reliability gap and its fix (spool or outbox).
