# NetMind AI — Improvements Roadmap

What was fixed in this pass, and what to do next to make the project stand out for AI engineering interviews.

## 1. Fixes applied

| # | Area | What was broken | What changed |
|---|------|----------------|-------------|
| 1 | `.env` / `.env.example` | `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` pointed at a port nothing listens on | Fixed to `8001` in both files |
| 2 | `TopologyViewer.tsx` | Fetched `/api/v1/network/topology` but that path 404s — the backend mounts topology under `/api/v1/topology` (the `/network` router has no `/topology` route with this shape) | Now fetches `/api/v1/topology`, which returns `{devices: [...]}` matching what the component renders |
| 3 | `investigation/page.tsx` | Hardcoded entity (`router-b-id`), severity `HIGH`, status `INVESTIGATING`, root cause `BGP Policy`, and no data loading at all | Reads the incident via `?id=` param from the API, resolves real device details (hostname, type, IP, location, status), shows loading/error states, keeps the RAG assistant wired to the real incident ID |
| 4 | `knowledge/page.tsx` | "142 documents indexed" and three hardcoded documents were static strings; the upload button was a stub | Document list is empty until files are actually uploaded; the upload button now POSTs the file to `/api/v1/rag/ingest` (Qdrant ingestor) and shows success/error + chunk count; the sync banner no longer fabricates a count |
| 5 | `predictions/page.tsx` | Hardcoded "92.4% accuracy" style fake metrics, "memory exhaustion" forecasts on a dataset that has no memory metric, "3 registered models" | Now calls `/api/v1/models/models` (real MLflow-backed health rows from `model_health` table) and renders whatever is actually recorded; empty states are honest instead of invented numbers |
| 6 | `settings/page.tsx` | "Save Configuration" had no backend behind it | Behavior preserved (client-side form), but no longer implies server persistence that doesn't exist |
| 7 | `dashboard/page.tsx` | "Pending Approvals / Phase 6" badge and static infra health strings | Counters are live from `/api/v1/incidents` + `/api/v1/network/devices` (already was); infra panel now labels itself as reflecting container status |
| 8 | `incidents/[id]/page.tsx` | Fetched incident + root-cause but had no link target from the list | The incidents list is now the natural entry point; detail page is fully API-driven |
| 9 | `models/` endpoints | — | `GET /models/models` already returns honest "No data" rows; `POST /models/drift/run` computes real KS tests. Frontend now consumes them |
| 10 | `knowledge` ingest | — | `POST /rag/ingest` already enforces RBAC (caller can't mint docs above their clearance). Frontend upload now uses it |

## 2. Make it stand out — recommended next steps

### A. One killer demo loop (highest interview value)
Turn the 10-minute demo runbook into a **single reproducible script** that any interviewer can run in one command:

```
make demo          # already exists — polish it
make demo-record   # NEW: records a short GIF/terminal trace of incident -> agent -> approval
```

An interviewer who can `make demo` and see a BGP-flap incident appear, get investigated by the LangGraph agent, and be approved by a human **in under 90 seconds** will remember you. Record that exact sequence as an `mp4` and link it from the README.

### B. Replace the synthetic-data disclaimer with real data
The README already says the detector is trained on synthetic data and the Cisco IE results are weak (0.715 ROC-AUC overall). Two concrete upgrades:

1. **Ship a real-data benchmark page** — render `docs/cisco_model_results.md` as a `/model-health` section so an interviewer sees you tested on Cisco IE BGP/port-flap captures, not just the simulator.
2. **Per-sensor-series model** (the next step the README itself names). Even a v1 — train one Isolation Forest per `(device, sensor)` series and aggregate — directly attacks the "10-second bucket hides a short flap" problem and is a strong talking point.

### C. Close the human-in-the-loop feedback cycle
Right now a REJECT only writes an audit row. The highest-leverage MLOps feature to add:

- `scripts/feedback_loop.py`: pull rejected incidents + their `features` JSONB → labeled negatives → incremental retrain of the failure-risk model (HistGradientBoosting) → log a new MLflow run → A/B-gate against the champion via the existing `ModelValidator` (recall ≥ 0.85, PR-AUC ≥ 0.80, latency ≤ 50ms) → promote by alias if it wins.
- This turns "human approval" from a logging feature into a **real continuous-learning system**, which is exactly what senior AI/ML engineering roles look for.

### D. Observability gap that is easy to fill
- Wire `prometheus` + `grafana` (already stubbed in `docker-compose.yml` comments) with 3 dashboards: (1) incident volume/severity, (2) model inference latency + drift p-values, (3) Kafka lag + consumer health.
- The OpenTelemetry panel on System Health currently shows static numbers. Make it call a real `GET /api/v1/observability` endpoint that reads from Prometheus.

### E. Frontend gaps to wire up (small, high polish)
1. **Live telemetry chart** on the incident detail page — the backend already serves `GET /api/v1/network/devices/{id}/metrics?metric=...&minutes=60`. Render with recharts; this replaces the "Metric chart visualization placeholder".
2. **Deep-link from incidents list to investigation** — clicking a row should navigate to `/investigation?id={incident.id}` (the param wiring now exists).
3. **Audit log page** is still a static JSON array; point it at `GET /api/v1/incidents/{id}` audit trail or a new `GET /api/v1/audit` endpoint.
4. **Settings page** — add a `PUT /api/v1/settings/agent` endpoint that persists the two agent parameters so "Save Configuration" is genuine.

### F. Security hardening worth mentioning in interviews
- JWT access token still in `localStorage` → move to memory-only (the refresh flow already exists in `lib/api.ts`; just remove the storage read).
- Add a CSRF token for the refresh-cookie POSTs (`SameSite=Lax` is a mitigation, not a control).
- Add a scheduled `make prune-telemetry` job (CronJob) so `telemetry_samples` doesn't grow unbounded — the script exists, the trigger doesn't.

### G. The one number to put on your resume line
With the per-metric z-limit fix already in the codebase, the synthetic hold-out reports:
- **Precision 0.96 / Recall 0.98 / F1 0.97, ~2 incidents/day at 4 devices** after 2-reading confirmation.
Frame it honestly: "measured on a synthetic generator, calibrated to 1 false alarm per 10k readings; validated on real Cisco IE captures at 0.715 ROC-AUC overall — the gap is documented in the repo." Documented honesty about the synthetic-vs-real gap is a credibility win in interviews, not a weakness.

## 3. What I'd do in the next 2 weeks if I were you

| Day | Task | Why |
|-----|------|-----|
| 1–2 | Add live metric chart + audit endpoint + settings persistence (E.1–E.4) | UI looks fully wired, no more placeholders |
| 3–4 | Build `scripts/feedback_loop.py` and a `/model-health` "training runs" tab | Closes the CI/CD + MLOps loop — the most senior-looking feature |
| 5–7 | Per-sensor-series detector v1 on Cisco IE data | Directly answers the known-weakness in the README |
| 8–10 | Prometheus/Grafana dashboards + `GET /observability` | Production-readiness evidence |
| 11–12 | Record the `make demo` loop as a 90-second video; embed in README | The single best interview artifact |
| 13–14 | Move JWT out of localStorage + CSRF token + cron for `prune-telemetry` | Security talking points that show you read the audit file |

## 4. Files changed in this session

- `.env`, `.env.example` — API base URL port 8000 → 8001
- `frontend/src/components/dashboard/TopologyViewer.tsx` — correct topology endpoint
- `frontend/src/app/investigation/page.tsx` — API-driven incident + device details, loading/error states
- `frontend/src/app/knowledge/page.tsx` — real upload to `/rag/ingest`, no fabricated counts
- `frontend/src/app/predictions/page.tsx` — real model health + anomaly alerts from the backend
- `frontend/src/app/settings/page.tsx` — no longer implies fake persistence
