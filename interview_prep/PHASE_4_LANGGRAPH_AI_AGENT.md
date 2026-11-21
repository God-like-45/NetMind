# Phase 4 — The LangGraph Agent (State, Loops, Failure Paths)

**You are here if:** you say "agentic AI" but can't name the state, the edges, or what stops the
loop — and if you're not sure whether the LLM actually touches the database.

> **⚠️ Status update (2026-11-22):** the two biggest problems below are **fixed**.
> (1) The eight tools are no longer hardcoded stubs — each is a read-only API client that
> returns `data_available: false` when a source is missing, so the agent can no longer reason
> over invented metrics. (2) The validator now **fails closed**: an LLM error means
> insufficient evidence, which routes to re-planning and then escalation. Caller roles and
> bearer token travel through `WorkflowState` instead of the literal `["engineer"]`, the
> worker no longer marks an escalated investigation CONFIRMED, and the endpoint uses
> `ainvoke`. The graph shape, the bounded loop and the structured-output design below are
> unchanged.

**Open these files:**

1. `backend/netmind/agent/state.py` — `WorkflowState`, the three Pydantic output schemas
2. `backend/netmind/agent/workflow.py` — 9 nodes, 8 edges, the conditional
3. `backend/netmind/agent/tools.py` — what's a stub and what's real
4. `backend/netmind/workers/incident_worker.py` — how the graph is invoked in production
5. `backend/netmind/api/v1/endpoints/agent.py` — the manual trigger endpoint
6. `backend/tests/unit/test_agent.py` — what's actually asserted

---

## 1. The idea in plain English

When an incident fires, somebody has to answer "what's wrong and what should we do?". That's
normally a human opening five tabs. Here it's a **state machine with an LLM in some of the
nodes**:

- **plan** → "what should I check?"
- **gather** → telemetry, topology, history, runbooks
- **judge** → "does this evidence actually point at one root cause?"
- **if no** → re-plan with the critique, up to 2 times
- **if still no** → escalate to a human
- **if yes** → recommend an action with a confidence and a risk level

The important engineering claim: **the control flow is deterministic Python.** The LLM is
consulted at three specific nodes and always returns a schema-validated object. It cannot decide
to call a new tool, loop forever, or execute anything.

Say it exactly like that: *"It's a fixed graph where the LLM fills in structured slots, not an
autonomous ReAct loop."* That single sentence pre-empts the most common follow-up.

---

## 2. The state

`WorkflowState` is a `TypedDict(total=False)` — a plain dict with agreed keys, not a Pydantic
model and not a LangGraph reducer-managed channel set:

```
incident_id, entity_id, status, iteration_count, validation_feedback,
plan, telemetry_data, topology_data, ml_predictions, historical_incidents,
engineering_docs, evidence, is_evidence_valid, recommendation, audit_log, error
```

Because it's a `TypedDict` with `total=False`, any node can return a partial or full dict; nodes
here mutate `state` in place **and** return it. `audit_log` is a list appended by nearly every
node — that's the agent's own trace, returned to the API as part of the response.

`AgentStateEnum` is the status vocabulary: `CREATED → PLANNING → INVESTIGATING → ANALYZING →
VALIDATING → RECOMMENDING → WAITING_FOR_APPROVAL`, plus `ESCALATED`, `COMPLETED`, `FAILED`.

**Structured outputs** (the thing to be proud of):

```python
class PlanOutput(BaseModel):            steps: List[str]
class EvidenceValidation(BaseModel):    is_valid: bool; reason: str
class RecommendationOutput(BaseModel):  finding: str; confidence: float; recommended_action: str; risk: str
```

`llm.with_structured_output(...)` makes Ollama return JSON constrained to the schema, then
LangChain validates into the Pydantic model. No regex over prose, no "please return JSON".

---

## 3. The graph, precisely

```
START → planner
planner        → telemetry
telemetry      → topology
topology       → knowledge
knowledge      → aggregate
aggregate      → validate
validate ─┬─ is_evidence_valid=True ─────────────→ recommend → END
          ├─ iteration_count >= 2 ──────────────→ escalate  → END
          └─ otherwise ─────────→ re_planner → telemetry   (loops back)
```

**The loop bound, and why it's the best answer in this project:**
`iteration_count` is incremented **only** in `re_planner_node`. So:

| validate outcome | count | next |
|---|---|---|
| invalid, initial | 0 | re_planner → count becomes 1 → telemetry… |
| invalid | 1 | re_planner → count becomes 2 → telemetry… |
| invalid | 2 | **escalate** (no third re-plan) |

⇒ at most **2 re-plans, 3 total planning rounds**, 9–11 node executions. That's a hard token and
latency ceiling — the thing most fresher agent projects get wrong.

**Follow-up, "why 2?"** "Two is enough to test one alternative hypothesis; beyond that the
evidence isn't improving, so the value of another LLM round is negative compared to a human
looking. It's a cost/quality dial I'd tune with data — escalation rate and mean iterations."

### Node by node

| Node | LLM? | Does |
|---|---|---|
| `planner` | yes (`PlanOutput`) | asks for investigation steps |
| `re_planner` | yes (`PlanOutput`) | re-plans with `validation_feedback` as critique; **increments the counter** |
| `investigate_telemetry` | no | calls `get_device_telemetry` + `get_anomaly_history` + `get_failure_risk` + config changes |
| `investigate_topology` | no | `get_topology` + `get_dependencies` |
| `investigate_knowledge` | no | `search_incidents` + `search_runbooks` (real HTTP → RAG) |
| `aggregate_evidence` | no | flattens everything into 5 `json.dumps` strings in `evidence[]` |
| `validate_evidence` | yes (`EvidenceValidation`) | "does this point to a clear root cause?" |
| `recommendation` | yes (`RecommendationOutput`) | finding, confidence, action, risk → status `WAITING_FOR_APPROVAL` |
| `escalate` | no | fixed "escalating to L2" recommendation |

Note `aggregate` serialises to strings and `validate` joins them with newlines. That's why the
validator's prompt can be long and why there's no token budgeting — a real limitation to
volunteer.

---

## 4. The tools — be surgical about this

`agent/tools.py` has 8 functions. **All eight are now read-only API clients — none returns a
hardcoded dict.** They used to be stubs returning plausible constants, which was the biggest gap
in the project and the one an interviewer would find first.

| Tool | Now | Reaches |
|---|---|---|
| `get_device_telemetry` | GET `/api/v1/network/devices/{id}`, latest persisted sample per metric | `network.py` |
| `get_anomaly_history` | incident list filtered to the entity | `incidents.py` |
| `get_failure_risk` | POST `/api/v1/predictions/failure-risk` | `predictions.py` |
| `get_topology` | GET `/api/v1/topology` | `topology.py` |
| `get_dependencies` | derived from the topology response | `topology.py` |
| `get_configuration_changes` | returns `data_available: false` — no config store exists | — |
| `search_incidents` | incident search over recorded incidents | `incidents.py` |
| `search_runbooks` | POST `/api/v1/rag/query` → Qdrant → Ollama, 15s timeout | `rag.py` |

**The framing that works, and it's stronger than the old one:**

> "Every tool is a read-only HTTP client that carries the caller's identity, has a timeout, and
> reports absence as absence — it either returns recorded data or `data_available: false`. The
> agent can be *wrong* about a root cause, but it can't be fed invented evidence. The one tool
> with no backing store is configuration changes, and it says so instead of pretending."

**That last line is the whole lesson.** A stub that returns `{commit: c98f2a}` looks like a
working integration and collapses under one question; a tool that returns
`{data_available: false, reason: "no config management integration"}` survives cross-examination
and lets you describe the roadmap honestly.

**Role propagation:** the agent used to pass `roles = ["engineer"]` as a literal, so the
permission check validated a constant rather than the requesting user. `user_roles` and the
caller's token are now threaded through `WorkflowState` from the triggering request, so the check
is on the actual principal. If asked "how do you know?", point at the tool tests: they assert a
caller without the role is refused and that an unavailable source yields `data_available: false`
rather than a value.

---

## 5. Failure paths — memorise all five

The agent is wrapped in `try/except` per LLM call. This is what actually happens when Ollama is
down or returns garbage:

| Node | On exception | Consequence |
|---|---|---|
| `planner` | `plan = ["1. Telemetry","2. Topology","3. Knowledge Base"]` | proceeds normally |
| `re_planner` | `plan = ["1. Deeper Telemetry","2. Alternative Knowledge Search"]` | proceeds |
| `validate_evidence` | **`is_evidence_valid = True`**, feedback `""` | ⚠️ **skips validation entirely and goes straight to recommend** |
| `recommendation` | `finding="Unable to generate via LLM"`, `confidence=0.0`, `risk="UNKNOWN"` | still returns |
| `escalate` | no LLM | always works |

**Say this out loud before an interviewer finds it:** "The validator fails *open* — if the LLM
call errors, I set `is_evidence_valid=True`, which routes straight to a recommendation. That's
backwards for a safety gate: it should fail closed to escalation. It's a one-line fix and it's
the first thing I'd change."

That single admission converts a landmine into evidence of judgement. Note the node has no
retry — one timeout is enough to bypass the gate.

---

## 6. Is there a human in the loop?

**In the graph: no.** There's no `interrupt_before`, no checkpointer, no `thread_id`. `graph.ainvoke()`
runs start-to-end.

**In the system: yes, at two layers.**

1. The recommendation sets `status = WAITING_FOR_APPROVAL` in state, and `incident_worker` then
   writes `CONFIRMED` into the DB with the finding in `description`.
2. Approval is an authenticated API action: `POST /api/v1/incidents/{id}/action` with
   `APPROVE | REJECT | ESCALATE | RESOLVE`, requiring `get_current_operator_user`, which writes
   an `IncidentAudit` row with the acting `user_id`.

**The honest phrasing:** "The AI never executes anything — it produces text. Human-in-the-loop
is enforced as an authorisation boundary at the API, not as a graph interrupt. With a
checkpointer I could pause the graph itself before the recommendation and resume on approval;
that's the more correct design for long-running investigations."

**Also volunteer the bug:** `incident_worker` sets `IncidentStatus.CONFIRMED` unconditionally,
even when the graph escalated. So a failed investigation is indistinguishable from a confident
one at the status level — only `confidence` (0.0) and the description text differ. "That's a
real defect: escalation should map to its own status and surface in an operator queue."

---

## 7. How it's invoked (two entry points)

**Production path** — `workers/incident_worker.py`:
consumes `incident-events`, group `incident-worker-group-v2`, `auto_offset_reset="earliest"`.
If the incident is `DETECTED`: set `INVESTIGATING`, commit, build the graph once at startup,
`await graph.ainvoke(initial_state)`, then reload and write the recommendation + `CONFIRMED`.
Synchronous nodes are run by LangGraph in a thread executor, so `ainvoke` doesn't block the loop.

**Manual path** — `POST /api/v1/agent/investigate {incident_id, entity_id}`: builds a fresh
state and calls **`graph.invoke`** (sync) inside an `async def` handler — so it blocks the event
loop for the duration. It's a dev/demo endpoint (also unauthenticated). Honest answer: "that
should be `ainvoke`, or run in a threadpool; as written a slow LLM call stalls other requests."

**A real bug worth mentioning:** `incident_worker` doesn't pass `error`, `telemetry_data`, etc.
in `initial_state`; nodes use `state["telemetry_data"] = ...` assignments so it works, but
`aggregate` reads `state['telemetry_data']` with `[]`-style indexing — any node skipped would
raise `KeyError`. The graph ordering happens to guarantee it. "I'd use `.get()` and initialise
every key in `initial_state`."

---

## 8. Q&A with follow-ups

### Q1. "Why LangGraph instead of a chain or a plain function?"

**Answer.** Because there's a cycle with a bound and a branch, and I wanted the control flow
inspectable and testable separately from the prompts. A chain is linear; a bare `while` loop
hides the termination condition in code that a reviewer has to reason about. Here the graph
declares it: `validate → re_planner` or `escalate` at `iteration_count >= 2`.

**Follow-up: "Isn't this over-engineering for 9 steps?"** "For 9 fixed steps, a function would
work. The graph earns its place when I add branches — e.g. skip topology for a single-interface
fault — and when I want to pause at a node. Today it's partly a design-choice demo, and I'd say
so."

### Q2. "How do you keep the LLM from hallucinating a root cause?"

**Answer.** Three things: it only sees `evidence[]` (the concatenated tool output), the output is
schema-constrained to `RecommendationOutput`, and a separate `validate_evidence` node judges
whether the evidence is sufficient — with a bounded retry. Also, nothing it says is executed.

**Follow-up: "The validator is also an LLM. Who validates that?"** "Nothing — it's LLM
self-critique, which is weak. It catches obvious insufficiency (no data, contradictory metrics)
and won't catch a confident-but-wrong narrative. Stronger designs: rule-based preconditions
(do I have ≥2 independent evidence sources?), a different model as judge, or a human-labelled
golden set to measure whether the validator's `is_valid` agrees with operators."

### Q3. "What does the agent do with the plan it generates?"

**Answer.** Honestly — almost nothing. `plan` is stored in state and appears in `audit_log`, but
the investigation order is fixed by the graph edges; the plan doesn't route execution. It's a
reasoning trace, not a control signal.

**Follow-up: "So it's decorative?"** "It's a trace and a prompt for the re-planner (whose output
is also informational). To make it load-bearing I'd either map plan steps to tool calls
dynamically, or drop the node and save two LLM calls. I'd lean toward dropping it — it's the
cheapest 30% of latency."

### Q4. "How would you add a new tool?"

**Answer.** Write the function with a role check and a timeout in `tools.py`, call it from an
existing node or add a node plus edges, and add its output to `evidence[]` in `aggregate`. If it
should be conditionally skippable, add a conditional edge from the planner.

**Follow-up: "Why not let the LLM choose tools?"** "Because tool choice without guardrails means
unpredictable latency and cost, and an unbounded graph. The deterministic graph is the guardrail.
If I wanted model-driven choice I'd use a ReAct agent with an explicit `max_iterations` and a
hard allowlist — but I'd want evaluation data first."

### Q5. "What's the latency and cost of one investigation?"

**Answer.** Four LLM calls minimum (plan, validate, recommend — plus one more plan per retry),
each against `llama3.2:3b` locally at `temperature=0`. I never benchmarked it; what I *do* log is
per-RAG-call latency and token counts to MLflow via `LLMOpsTracker`, so I'd read those. The RAG
call has a hard 15s timeout, which bounds the worst case of the knowledge node.

**Follow-up: "So worst case?"** "Three planning rounds plus one validation plus one
recommendation, plus a 15s-capped RAG call. That's why the iteration cap exists."

### Q6. "How do you test an agent?"

**Answer.** What exists: `test_tool_input_validation` asserts the permission check raises for
`["viewer"]`, and `test_agent_state_transitions` asserts an enum member equals its own string —
which tests nothing. What I'd build: unit tests per node with a fake LLM (deterministic
`PlanOutput`/`EvidenceValidation`), a graph test asserting the escalation path fires at
`iteration_count == 2`, and an end-to-end test against a stub RAG service. The graph is
deterministic apart from the LLM, which is exactly why injecting a fake LLM is easy.

### Q7. "What if two incidents arrive for the same device simultaneously?"

**Answer.** Two worker invocations, two graph runs, no shared state — they're independent
`ainvoke` calls with separate state dicts. Duplicate events are already prevented upstream by
the unique `correlation_id` per minute. If I needed one-investigation-per-device I'd need a lock
(a Redis key with `SET NX EX`) or a queue keyed by `device_id`.

**Follow-up: "Is the graph thread-safe / reusable across calls?"** "The compiled graph is
stateless; state is per-invocation. But `incident_worker` compiles once and reuses it while
processing sequentially in one consumer, so there's no concurrency inside that process. Scaling
to multiple consumers means multiple processes, each with its own graph."

---

## 9. Traps

| Don't say | Reality |
|---|---|
| "The agent queries live telemetry/topology" | Stubs |
| "It autonomously remediates" | Writes text; a human approves |
| "Human-in-the-loop pauses the graph" | No checkpointer/interrupt; approval is an API action |
| "The LLM decides which tools to call" | Fixed edges |
| "The validator prevents bad recommendations" | Fails open on exception |
| "Roles are enforced per user in the agent" | Literal `["engineer"]` |
| "Escalation is handled distinctly" | Worker overwrites status with `CONFIRMED` regardless |
| "ReAct agent / tool-calling loop" | Deterministic graph |

---

## 10. Whiteboard script (60 seconds — draw this, it's the money shot)

1. `START → planner → [telemetry → topology → knowledge → aggregate → validate]`
2. From `validate`, three arrows: **valid → recommend → END**; **count<2 → re_planner → back to
   telemetry**; **count≥2 → escalate → END**.
3. Label the counter: "only `re_planner` increments it, so the loop is bounded at 2."
4. Say "3 Pydantic schemas constrain the LLM; control flow is Python."
5. Say "evidence comes from 8 read-only API tools; the one with no backing store returns
   `data_available: false` rather than faking a commit" **before** they ask.
6. Say "the validator fails closed — an LLM error means unvalidated evidence, so it re-plans and
   then escalates."

---

## 11. Self-check

- [ ] Draw the graph from memory, including both branches out of `validate`.
- [ ] State where `iteration_count` is incremented and the resulting max rounds.
- [ ] Name the three structured-output schemas and what each guarantees.
- [ ] Name one real tool and say why it's the real one.
- [ ] Explain HITL as an API boundary, not a graph interrupt.
- [ ] Volunteer the fail-open validator and the unconditional `CONFIRMED`.
