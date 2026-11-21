"""
The investigation graph.

Shape (unchanged):
    START -> planner -> telemetry -> topology -> knowledge -> aggregate -> validate
    validate -> recommend        (evidence sufficient)
    validate -> re_planner       (insufficient, iteration_count < 2)  -> back to telemetry
    validate -> escalate         (insufficient, iteration_count >= 2)

Control flow is deterministic Python. The LLM is consulted at exactly three nodes and
always returns a schema-validated object, so it cannot add nodes, choose tools, or loop.

Failure policy (fixed): the validator now fails CLOSED. If the LLM call errors, the
evidence is treated as insufficient, which routes to re-planning and then escalation.
The previous version set `is_evidence_valid = True` on error, which bypassed the safety
gate and produced a recommendation with no validation at all.
"""

from langgraph.graph import StateGraph, START, END
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
import json
import os

from netmind.agent.state import (
    WorkflowState,
    AgentStateEnum,
    PlanOutput,
    EvidenceValidation,
    RecommendationOutput,
)
from netmind.agent.tools import (
    get_device_telemetry,
    get_anomaly_history,
    get_failure_risk,
    get_topology,
    get_dependencies,
    get_configuration_changes,
    search_incidents,
    search_runbooks,
)

ollama_host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
llm = ChatOllama(model="llama3.2:3b", temperature=0, base_url=ollama_host)


def _audit(state: WorkflowState, action: str, **extra) -> None:
    """Append to the agent's own trace without assuming the key exists."""
    state.setdefault("audit_log", []).append({"action": action, **extra})


def _roles(state: WorkflowState) -> list[str]:
    return state.get("user_roles") or ["viewer"]


def _token(state: WorkflowState) -> str | None:
    return state.get("user_token")


def _is_available(evidence: object) -> bool:
    """True when a tool reported usable data (or returned a non-empty list)."""
    if isinstance(evidence, dict):
        return bool(evidence.get("data_available"))
    if isinstance(evidence, list):
        return any(
            (item.get("data_available", True) if isinstance(item, dict) else True)
            for item in evidence
        )
    return evidence is not None


def planner_node(state: WorkflowState) -> WorkflowState:
    state["iteration_count"] = state.get("iteration_count", 0)
    state["status"] = AgentStateEnum.PLANNING
    _audit(state, "planning", entity=state.get("entity_id"))

    planner_llm = llm.with_structured_output(PlanOutput)
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are an expert telecom network planner. Generate a step-by-step "
                "investigation plan for incident {incident_id} on entity {entity_id}.",
            ),
            ("user", "Please provide the plan."),
        ]
    )
    chain = prompt | planner_llm

    try:
        res = chain.invoke(
            {"incident_id": state.get("incident_id"), "entity_id": state.get("entity_id")}
        )
        state["plan"] = res.steps
    except Exception as exc:  # noqa: BLE001
        _audit(state, "planner_fallback", error=str(exc))
        state["plan"] = ["1. Telemetry", "2. Topology", "3. Knowledge Base"]
    return state


def re_planner_node(state: WorkflowState) -> WorkflowState:
    state["iteration_count"] = state.get("iteration_count", 0) + 1
    state["status"] = AgentStateEnum.PLANNING
    _audit(
        state,
        "re_planning",
        iteration=state["iteration_count"],
        feedback=state.get("validation_feedback"),
    )

    planner_llm = llm.with_structured_output(PlanOutput)
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are an expert telecom network planner. The previous investigation "
                "failed because: {feedback}. Generate a revised step-by-step "
                "investigation plan for incident {incident_id} on entity {entity_id}.",
            ),
            ("user", "Please provide the revised plan."),
        ]
    )
    chain = prompt | planner_llm

    try:
        res = chain.invoke(
            {
                "incident_id": state.get("incident_id"),
                "entity_id": state.get("entity_id"),
                "feedback": state.get("validation_feedback", "Unknown reasons"),
            }
        )
        state["plan"] = res.steps
    except Exception as exc:  # noqa: BLE001
        _audit(state, "re_planner_fallback", error=str(exc))
        state["plan"] = ["1. Deeper Telemetry", "2. Alternative Knowledge Search"]
    return state


def investigate_telemetry_node(state: WorkflowState) -> WorkflowState:
    state["status"] = AgentStateEnum.INVESTIGATING
    _audit(state, "telemetry_investigation")
    roles, token = _roles(state), _token(state)
    entity_id = state["entity_id"]

    telemetry = get_device_telemetry(entity_id, roles, token)
    state["telemetry_data"] = telemetry

    # Feature vector only exists if the device endpoint reported one.
    features = {}
    if telemetry.get("data_available"):
        raw = telemetry.get("data", {}).get("metrics") or {}
        features = {k: v for k, v in raw.items() if isinstance(v, (int, float))}

    state["ml_predictions"] = {
        "history": get_anomaly_history(entity_id, roles, token),
        "risk": get_failure_risk(entity_id, roles, features, token),
    }
    state["telemetry_data"] = {
        **telemetry,
        "config_changes": get_configuration_changes(entity_id, roles, token),
    }
    return state


def investigate_topology_node(state: WorkflowState) -> WorkflowState:
    _audit(state, "topology_investigation")
    roles, token = _roles(state), _token(state)
    state["topology_data"] = {
        "topology": get_topology(state["entity_id"], roles, token),
        "dependencies": get_dependencies(state["entity_id"], roles, token),
    }
    return state


def investigate_knowledge_node(state: WorkflowState) -> WorkflowState:
    _audit(state, "knowledge_retrieval")
    roles, token = _roles(state), _token(state)

    # Query is built from what is actually known about the entity and the incident.
    entity_id = state["entity_id"]
    severity = ""
    telemetry = state.get("telemetry_data") or {}
    if telemetry.get("data_available"):
        severity = telemetry.get("data", {}).get("identity", {}).get("status", "")
    query = f"troubleshooting {entity_id} {severity}".strip()

    state["historical_incidents"] = search_incidents(query, roles, token)
    state["engineering_docs"] = search_runbooks(query, roles, token)
    return state


def aggregate_evidence_node(state: WorkflowState) -> WorkflowState:
    state["status"] = AgentStateEnum.ANALYZING
    _audit(state, "aggregate_evidence")

    sections = {
        "telemetry": state.get("telemetry_data"),
        "ml_predictions": state.get("ml_predictions"),
        "topology": state.get("topology_data"),
        "historical_incidents": state.get("historical_incidents"),
        "engineering_docs": state.get("engineering_docs"),
    }

    evidence = [f"{name}: {json.dumps(value, default=str)}" for name, value in sections.items()]
    state["evidence"] = evidence

    # Record which sources actually produced data; the validator is told to weigh this.
    available = {
        name: _is_available(value) for name, value in sections.items() if value is not None
    }
    state["evidence_availability"] = available
    return state


def validate_evidence_node(state: WorkflowState) -> WorkflowState:
    state["status"] = AgentStateEnum.VALIDATING
    _audit(state, "validate_evidence")

    availability = state.get("evidence_availability") or {}
    if not any(availability.values()):
        # No source returned usable data: do not spend an LLM call pretending to judge it.
        state["is_evidence_valid"] = False
        state["validation_feedback"] = "No evidence source returned usable data."
        _audit(state, "validate_no_data")
        return state

    validator_llm = llm.with_structured_output(EvidenceValidation)
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are an AI auditor. Validate if the provided evidence points to a "
                "clear root cause. Sources marked data_available=false must not be "
                "treated as evidence. Evidence: {evidence}",
            ),
            ("user", "Is the evidence valid?"),
        ]
    )
    chain = prompt | validator_llm

    try:
        res = chain.invoke({"evidence": "\n".join(state.get("evidence", []))})
        state["is_evidence_valid"] = res.is_valid
        state["validation_feedback"] = res.reason
    except Exception as exc:  # noqa: BLE001
        # FAIL CLOSED: an unavailable validator must never authorise a recommendation.
        _audit(state, "validator_fallback", error=str(exc))
        state["is_evidence_valid"] = False
        state["validation_feedback"] = (
            "Evidence validator unavailable; treated as insufficient evidence."
        )
    return state


def recommendation_node(state: WorkflowState) -> WorkflowState:
    state["status"] = AgentStateEnum.RECOMMENDING
    _audit(state, "generate_recommendation")

    recommender_llm = llm.with_structured_output(RecommendationOutput)
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "Based on the evidence, provide a root cause finding, confidence score, "
                "recommended action, and risk. Evidence: {evidence}",
            ),
            ("user", "Generate the recommendation."),
        ]
    )
    chain = prompt | recommender_llm

    try:
        res = chain.invoke({"evidence": "\n".join(state.get("evidence", []))})
        state["recommendation"] = res.model_dump()
    except Exception as exc:  # noqa: BLE001
        _audit(state, "recommendation_fallback", error=str(exc))
        state["recommendation"] = {
            "finding": "Unable to generate a recommendation: language model unavailable.",
            "confidence": 0.0,
            "recommended_action": "Manual review required",
            "risk": "UNKNOWN",
        }

    state["status"] = AgentStateEnum.WAITING_FOR_APPROVAL
    return state


def escalate_node(state: WorkflowState) -> WorkflowState:
    state["status"] = AgentStateEnum.ESCALATED
    _audit(state, "escalate_to_L2")
    state["recommendation"] = {
        "finding": "Automated investigation exhausted without conclusive evidence. Escalating to L2 support.",
        "confidence": 0.0,
        "recommended_action": "Manual review required by Tier 2 Network Engineer.",
        "risk": "UNKNOWN",
    }
    return state


def route_after_validation(state: WorkflowState) -> str:
    """Conditional edge out of `validate`. Exposed for unit testing."""
    if state.get("is_evidence_valid", False):
        return "recommend"
    if state.get("iteration_count", 0) >= 2:
        return "escalate"
    return "re_planner"


def build_investigation_graph():
    builder = StateGraph(WorkflowState)

    builder.add_node("planner", planner_node)
    builder.add_node("re_planner", re_planner_node)
    builder.add_node("telemetry", investigate_telemetry_node)
    builder.add_node("topology", investigate_topology_node)
    builder.add_node("knowledge", investigate_knowledge_node)
    builder.add_node("aggregate", aggregate_evidence_node)
    builder.add_node("validate", validate_evidence_node)
    builder.add_node("recommend", recommendation_node)
    builder.add_node("escalate", escalate_node)

    builder.add_edge(START, "planner")
    builder.add_edge("planner", "telemetry")
    builder.add_edge("re_planner", "telemetry")
    builder.add_edge("telemetry", "topology")
    builder.add_edge("topology", "knowledge")
    builder.add_edge("knowledge", "aggregate")
    builder.add_edge("aggregate", "validate")

    builder.add_conditional_edges("validate", route_after_validation)

    builder.add_edge("recommend", END)
    builder.add_edge("escalate", END)

    return builder.compile()
