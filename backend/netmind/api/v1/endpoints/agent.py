import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from netmind.agent.state import AgentStateEnum
from netmind.agent.workflow import build_investigation_graph
from netmind.api.dependencies import (
    Principal,
    rag_roles_for,
    require_operator_or_service,
)

logger = logging.getLogger(__name__)

router = APIRouter()
graph = build_investigation_graph()


class InvestigationRequest(BaseModel):
    incident_id: str
    entity_id: str


class InvestigationResponse(BaseModel):
    status: str
    finding: str
    confidence: float
    recommended_action: str
    risk: str
    audit_log: list


@router.post("/investigate", response_model=InvestigationResponse)
async def run_investigation(
    req: InvestigationRequest,
    request: Request,
    principal: Principal = Depends(require_operator_or_service),
):
    """
    Run an investigation on demand.

    Requires an authenticated operator (or a trusted internal service). The caller's
    roles and bearer token are threaded into the graph so tool calls are authorised as
    that caller - previously the nodes hardcoded `["engineer"]`.
    """
    if principal.is_service:
        roles = ["admin", "engineer"]
    else:
        roles = rag_roles_for(principal.user)

    authorization = request.headers.get("Authorization", "")
    user_token = (
        authorization.removeprefix("Bearer ").strip() if authorization.startswith("Bearer ") else None
    )

    initial_state = {
        "incident_id": req.incident_id,
        "entity_id": req.entity_id,
        "status": AgentStateEnum.CREATED,
        "plan": [],
        "telemetry_data": {},
        "topology_data": {},
        "ml_predictions": {},
        "historical_incidents": [],
        "engineering_docs": [],
        "evidence": [],
        "is_evidence_valid": False,
        "recommendation": {},
        "audit_log": [],
        "iteration_count": 0,
        "validation_feedback": "",
        "user_roles": roles,
        "user_token": user_token,
        "evidence_availability": {},
    }

    try:
        # ainvoke, not invoke: `invoke` blocked the event loop for the whole run, so a
        # slow LLM call stalled every other request on this worker.
        result = await graph.ainvoke(initial_state)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Investigation failed for incident %s", req.incident_id)
        raise HTTPException(status_code=500, detail="Investigation failed") from exc

    recommendation = result.get("recommendation", {})
    return InvestigationResponse(
        status=str(result.get("status", AgentStateEnum.FAILED)),
        finding=recommendation.get("finding", ""),
        confidence=float(recommendation.get("confidence", 0.0) or 0.0),
        recommended_action=recommendation.get("recommended_action", ""),
        risk=recommendation.get("risk", "UNKNOWN"),
        audit_log=result.get("audit_log", []),
    )
