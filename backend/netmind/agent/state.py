from enum import Enum
from typing import Any, TypedDict

from pydantic import BaseModel, Field


class AgentStateEnum(str, Enum):  # noqa: UP042 - keep str+Enum for JSON serialisation
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    INVESTIGATING = "INVESTIGATING"
    ANALYZING = "ANALYZING"
    VALIDATING = "VALIDATING"
    RECOMMENDING = "RECOMMENDING"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    ESCALATED = "ESCALATED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class WorkflowState(TypedDict, total=False):
    incident_id: str
    entity_id: str
    status: AgentStateEnum
    iteration_count: int
    validation_feedback: str
    plan: list[str]
    telemetry_data: dict[str, Any]
    topology_data: dict[str, Any]
    ml_predictions: dict[str, Any]
    historical_incidents: list[dict[str, Any]]
    engineering_docs: list[dict[str, Any]]
    evidence: list[str]
    is_evidence_valid: bool
    recommendation: dict[str, Any]
    audit_log: list[dict[str, Any]]
    error: str | None
    # Caller identity for tool authorisation. Set from the authenticated principal;
    # never hardcoded inside a node.
    user_roles: list[str]
    user_token: str | None
    # Per-source availability, so the validator can discount missing evidence.
    evidence_availability: dict[str, bool]


# Structured output schemas for the LLM
class PlanOutput(BaseModel):
    steps: list[str] = Field(description="List of steps to investigate the incident.")


class EvidenceValidation(BaseModel):
    is_valid: bool = Field(description="True if the evidence strongly supports a root cause.")
    reason: str = Field(description="Explanation of the validation decision.")


class RecommendationOutput(BaseModel):
    finding: str = Field(description="Summary of the root cause finding.")
    confidence: float = Field(description="Confidence score from 0.0 to 1.0.")
    recommended_action: str = Field(description="Step-by-step recommended action.")
    risk: str = Field(description="Risk level of applying the recommendation (e.g., LOW, HIGH).")
