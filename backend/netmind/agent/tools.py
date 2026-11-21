"""
Agent tools.

Every tool is a thin, read-only client of the platform API. This replaces the earlier
implementation, which returned hardcoded dictionaries (`latency: 45.2`, `failure_probability:
0.82`) and therefore let the agent reason over fabricated evidence.

Contract
--------
Each tool returns a dict that ALWAYS contains `data_available`. When a dependency cannot
be reached or has no data, the tool returns

    {"data_available": False, "error": "...", "source": "..."}

instead of inventing values. The graph's validator is fail-closed, so unavailable
evidence leads to escalation rather than a confident recommendation.

Authorisation: every tool takes the caller's roles and raises PermissionError when the
caller is not operator-class. Calls to the API carry the caller's bearer token when one
is present, or the configured `X-Internal-Key` for worker-initiated investigations.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List

import httpx

logger = logging.getLogger(__name__)

API_BASE = os.environ.get("NETMIND_API_BASE_URL", "http://localhost:8001").rstrip("/")
HTTP_TIMEOUT = 5.0


def _internal_key() -> str | None:
    """Shared service key, resolved lazily so it matches the API's configuration."""
    try:
        from netmind.core.security import get_internal_api_key

        return get_internal_api_key()
    except Exception:  # noqa: BLE001 - tools must work in isolation for tests
        return os.environ.get("INTERNAL_API_KEY")

# Roles permitted to read operational telemetry.
_OPERATOR_ROLES = {"engineer", "admin", "network engineer", "ml engineer", "operator"}


def _check_permission(current_user_roles: List[str] | None) -> None:
    roles = {str(r).lower() for r in (current_user_roles or [])}
    if not (roles & _OPERATOR_ROLES):
        raise PermissionError("Access denied: operator privileges required")


def _headers(token: str | None) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    internal = _internal_key()
    if internal:
        headers["X-Internal-Key"] = internal
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _unavailable(source: str, error: str) -> Dict[str, Any]:
    return {"data_available": False, "source": source, "error": error, "timestamp": time.time()}


def _get(
    path: str,
    *,
    source: str,
    roles: List[str] | None,
    token: str | None = None,
    params: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    _check_permission(roles)
    try:
        response = httpx.get(
            f"{API_BASE}{path}",
            headers=_headers(token),
            params=params,
            timeout=HTTP_TIMEOUT,
        )
        if response.status_code in (401, 403):
            return _unavailable(source, f"not authorised (HTTP {response.status_code})")
        response.raise_for_status()
        return {"data_available": True, "source": source, "data": response.json()}
    except Exception as exc:  # noqa: BLE001 - tool boundary converts failures to data
        logger.warning("Tool %s failed: %s", source, exc)
        return _unavailable(source, str(exc))


def _post(
    path: str,
    *,
    source: str,
    roles: List[str] | None,
    payload: Dict[str, Any],
    token: str | None = None,
) -> Dict[str, Any]:
    _check_permission(roles)
    try:
        response = httpx.post(
            f"{API_BASE}{path}", headers=_headers(token), json=payload, timeout=HTTP_TIMEOUT
        )
        if response.status_code in (401, 403):
            return _unavailable(source, f"not authorised (HTTP {response.status_code})")
        response.raise_for_status()
        return {"data_available": True, "source": source, "data": response.json()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("Tool %s failed: %s", source, exc)
        return _unavailable(source, str(exc))


# ─── Telemetry & device context ───────────────────────────────────────────────


def get_device_telemetry(
    entity_id: str, current_user_roles: List[str], token: str | None = None
) -> Dict[str, Any]:
    """
    Latest observed metric snapshot for a device.

    Served by GET /api/v1/network/devices/{id}, which reports the metrics recorded on
    the most recent incident for that device (there is no telemetry time-series store,
    so the endpoint is explicit about whether it has data).
    """
    return _get(
        f"/api/v1/network/devices/{entity_id}",
        source="device_telemetry",
        roles=current_user_roles,
        token=token,
    )


def get_anomaly_history(
    entity_id: str, current_user_roles: List[str] | None = None, token: str | None = None
) -> Dict[str, Any]:
    """Recent incidents for this entity (the platform's anomaly record)."""
    result = _get(
        "/api/v1/incidents",
        source="incident_history",
        roles=current_user_roles,
        token=token,
        params={"limit": 100},
    )
    if not result["data_available"]:
        return result

    incidents = result["data"]
    if not isinstance(incidents, list):
        return _unavailable("incident_history", "unexpected response shape")

    matching = [i for i in incidents if i.get("entity_id") == entity_id]
    return {
        "data_available": bool(matching),
        "source": "incident_history",
        "count": len(matching),
        "recent_anomalies": [
            {
                "id": i.get("id"),
                "title": i.get("title"),
                "severity": i.get("severity"),
                "status": i.get("status"),
                "detected_at": i.get("detection_timestamp") or i.get("created_at"),
            }
            for i in matching[:10]
        ],
    }


def get_failure_risk(
    entity_id: str,
    current_user_roles: List[str] | None = None,
    features: Dict[str, float] | None = None,
    token: str | None = None,
) -> Dict[str, Any]:
    """
    Model-backed failure probability.

    Requires a feature map; without one there is nothing to score, and the tool says so
    rather than returning a plausible-looking constant.
    """
    if not features:
        return _unavailable(
            "failure_risk", "no feature vector available for this entity"
        )
    return _post(
        "/api/v1/predictions/failure-risk",
        source="failure_risk",
        roles=current_user_roles,
        payload={"entity_id": entity_id, "entity_type": "device", "features": features},
        token=token,
    )


# ─── Topology & dependencies ──────────────────────────────────────────────────


def get_topology(
    entity_id: str, current_user_roles: List[str] | None = None, token: str | None = None
) -> Dict[str, Any]:
    """Neighbouring nodes for this entity from the topology graph."""
    result = _get(
        "/api/v1/topology", source="topology", roles=current_user_roles, token=token
    )
    if not result["data_available"]:
        return result

    graph = result["data"]
    nodes = {n.get("id"): n for n in graph.get("nodes", [])}
    if entity_id not in nodes:
        return _unavailable("topology", f"entity {entity_id} not present in topology")

    neighbours = {
        link.get("target") if link.get("source") == entity_id else link.get("source")
        for link in graph.get("links", [])
        if entity_id in (link.get("source"), link.get("target"))
    }
    neighbours.discard(None)

    return {
        "data_available": True,
        "source": "topology",
        "node": nodes[entity_id],
        "neighbours": [
            {"id": n, "label": nodes.get(n, {}).get("label"), "type": nodes.get(n, {}).get("type")}
            for n in neighbours
        ],
    }


def get_dependencies(
    entity_id: str, current_user_roles: List[str] | None = None, token: str | None = None
) -> Dict[str, Any]:
    """
    Services registered in the topology catalogue.

    The schema has no device→service edge, so this reports *known* services and states
    plainly that the association is not modelled. It does not invent affected services.
    """
    result = _get(
        "/api/v1/topology", source="dependencies", roles=current_user_roles, token=token
    )
    if not result["data_available"]:
        return result

    services = [
        {"id": n.get("id"), "name": n.get("label")}
        for n in result["data"].get("nodes", [])
        if n.get("type") == "service"
    ]
    return {
        "data_available": bool(services),
        "source": "dependencies",
        "services": services,
        "note": "device-to-service mapping is not modelled; listing catalogue only",
    }


def get_configuration_changes(
    entity_id: str, current_user_roles: List[str] | None = None, token: str | None = None
) -> Dict[str, Any]:
    """Configuration change history. Not collected by this deployment."""
    _check_permission(current_user_roles)
    return _unavailable(
        "config_changes", "no configuration-change feed is ingested by this deployment"
    )


# ─── Knowledge retrieval ──────────────────────────────────────────────────────


def search_incidents(
    query: str, current_user_roles: List[str] | None = None, token: str | None = None
) -> List[Dict[str, Any]]:
    """Keyword match over the incident archive."""
    result = _get(
        "/api/v1/incidents",
        source="incident_search",
        roles=current_user_roles,
        token=token,
        params={"limit": 100},
    )
    if not result["data_available"] or not isinstance(result["data"], list):
        return []

    terms = {t for t in query.lower().replace(":", " ").split() if len(t) > 3}
    matches = []
    for incident in result["data"]:
        haystack = f"{incident.get('title', '')} {incident.get('description', '')}".lower()
        if terms and any(term in haystack for term in terms):
            matches.append(
                {
                    "id": incident.get("id"),
                    "title": incident.get("title"),
                    "status": incident.get("status"),
                    "resolution": incident.get("resolution"),
                }
            )
    return matches[:5]


def search_runbooks(
    query: str, current_user_roles: List[str] | None = None, token: str | None = None
) -> List[Dict[str, Any]]:
    """
    Answer a runbook question through the RAG service.

    The service derives document permissions from the authenticated principal, so no
    roles are sent in the body (an earlier version let the client assert its own roles).
    """
    _check_permission(current_user_roles)
    try:
        response = httpx.post(
            f"{API_BASE}/api/v1/rag/query",
            headers=_headers(token),
            json={"query": query, "top_k": 3},
            timeout=15.0,
        )
        if response.status_code in (401, 403):
            return [
                {
                    "source": "rag",
                    "content": "Knowledge base access was denied for this caller.",
                    "data_available": False,
                }
            ]
        response.raise_for_status()
        data = response.json()
        answer = data.get("answer", "")
        citations = data.get("citations", [])
        if not answer:
            return [{"source": "rag", "content": "No answer returned.", "data_available": False}]
        return [
            {
                "source": "rag_answer",
                "content": answer,
                "citations": citations,
                "fallback_active": data.get("fallback_active", False),
                "data_available": True,
            }
        ] + [{"source": "rag_citation", "content": c, "data_available": True} for c in citations]
    except Exception as exc:  # noqa: BLE001
        logger.warning("RAG tool failed: %s", exc)
        return [{"source": "rag", "content": f"Retrieval failed: {exc}", "data_available": False}]
