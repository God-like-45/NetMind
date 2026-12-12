from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from netmind.models.incident import IncidentStatus


class RootCauseCandidate(BaseModel):
    hypothesis: str = Field(..., description="Model-generated hypothesis")
    evidence: list[str] = Field(..., description="Evidence supporting the candidate")
    score: float = Field(..., description="Confidence score")


class IncidentAuditBase(BaseModel):
    action: str
    timestamp: datetime
    user_id: str | None = None
    details: dict[str, Any] | None = None


class IncidentAuditResponse(IncidentAuditBase):
    id: str

    class Config:
        from_attributes = True


class IncidentBase(BaseModel):
    title: str
    description: str | None = None
    severity: str
    status: IncidentStatus = IncidentStatus.DETECTED
    entity_id: str
    entity_type: str

    detection_timestamp: datetime | None = None
    triggering_metric: str | None = None
    observed_value: float | None = None
    expected_value: float | None = None

    related_telemetry: dict[str, Any] | None = None
    related_devices: list[str] | None = None
    topology_relationships: dict[str, Any] | None = None
    recent_config_changes: list[dict[str, Any]] | None = None
    related_incidents: list[str] | None = None

    candidate_root_causes: list[RootCauseCandidate] | None = None
    recommended_actions: list[str] | None = None

    human_approval_state: str | None = None
    resolution: str | None = None

    model_version: str | None = None
    features: dict[str, Any] | None = None
    correlation_id: str | None = None


class IncidentCreate(IncidentBase):
    pass


class IncidentUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    severity: str | None = None
    status: IncidentStatus | None = None
    human_approval_state: str | None = None
    resolution: str | None = None


class IncidentActionRequest(BaseModel):
    action: str = Field(..., description="E.g., Approve, Reject, Escalate, Resolve")
    resolution_notes: str | None = None


class IncidentResponse(IncidentBase):
    id: str
    created_at: datetime
    updated_at: datetime
    audit_trail: list[IncidentAuditResponse] | None = None

    class Config:
        from_attributes = True
