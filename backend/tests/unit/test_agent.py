"""Agent unit tests.

These previously asserted that an enum member equals its own string literal, which tested
nothing. They now cover the behaviours that matter:

- tool authorisation is enforced before any I/O
- an unreachable dependency is reported as unavailable instead of fabricated
- the graph routes to escalation after the retry budget is spent (bounded loop)
- the validator fails CLOSED when the LLM is unavailable
"""

from unittest.mock import MagicMock

import pytest
from netmind.agent.tools import _check_permission, get_device_telemetry, get_failure_risk


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_tool_requires_operator_role():
    with pytest.raises(PermissionError):
        _check_permission(["viewer"])
    with pytest.raises(PermissionError):
        _check_permission(["contractor"])
    with pytest.raises(PermissionError):
        _check_permission(None)


@pytest.mark.parametrize("role", ["engineer", "admin", "ADMIN", "network engineer"])
def test_tool_allows_operator_roles(role):
    _check_permission([role])  # must not raise


def test_telemetry_returns_real_payload(monkeypatch):
    monkeypatch.setattr(
        "netmind.agent.tools.httpx.get",
        lambda *a, **kw: _FakeResponse(
            {"identity": {"hostname": "router-core-01"}, "metrics": {"cpu_usage_percent": 91.0}}
        ),
    )

    result = get_device_telemetry("router-core-01", ["engineer"])
    assert result["data_available"] is True
    assert result["data"]["metrics"]["cpu_usage_percent"] == 91.0


def test_telemetry_reports_unavailable_instead_of_fabricating(monkeypatch):
    def boom(*args, **kwargs):
        raise ConnectionError("api down")

    monkeypatch.setattr("netmind.agent.tools.httpx.get", boom)

    result = get_device_telemetry("router-core-01", ["engineer"])
    assert result["data_available"] is False
    assert "error" in result
    # Critically: no invented metric values.
    assert "data" not in result


def test_failure_risk_without_features_makes_no_call(monkeypatch):
    def should_not_be_called(*args, **kwargs):  # pragma: no cover
        raise AssertionError("network call made without features")

    monkeypatch.setattr("netmind.agent.tools.httpx.post", should_not_be_called)

    result = get_failure_risk("router-core-01", ["engineer"], features={})
    assert result["data_available"] is False


# ─── Graph behaviour (requires langgraph) ────────────────────────────────────


def test_retry_budget_routes_to_escalation():
    pytest.importorskip(
        "langgraph", reason="langgraph is a runtime dependency; not installed in this env"
    )
    from netmind.agent.workflow import route_after_validation

    # Evidence valid -> recommend, regardless of iteration count.
    assert route_after_validation({"is_evidence_valid": True, "iteration_count": 5}) == "recommend"

    # Invalid with budget remaining -> re-plan.
    assert (
        route_after_validation({"is_evidence_valid": False, "iteration_count": 0}) == "re_planner"
    )
    assert (
        route_after_validation({"is_evidence_valid": False, "iteration_count": 1}) == "re_planner"
    )

    # Invalid with the budget spent -> escalate. This is the loop bound.
    assert route_after_validation({"is_evidence_valid": False, "iteration_count": 2}) == "escalate"
    assert route_after_validation({"is_evidence_valid": False, "iteration_count": 9}) == "escalate"


def test_validation_skips_llm_when_nothing_available(monkeypatch):
    pytest.importorskip("langgraph", reason="langgraph not installed")
    from netmind.agent import workflow

    called = {"n": 0}

    def fail_if_called(*args, **kwargs):  # pragma: no cover
        called["n"] += 1
        raise AssertionError("LLM should not be consulted without evidence")

    # ChatOllama is a Pydantic model, so the method cannot be set on the instance.
    # Replace the module-level LLM object instead.
    fake_llm = MagicMock()
    fake_llm.with_structured_output.side_effect = fail_if_called
    monkeypatch.setattr(workflow, "llm", fake_llm)

    state = {
        "evidence": [],
        "evidence_availability": {"telemetry": False, "topology": False},
        "audit_log": [],
    }
    result = workflow.validate_evidence_node(state)

    assert result["is_evidence_valid"] is False
    assert called["n"] == 0
