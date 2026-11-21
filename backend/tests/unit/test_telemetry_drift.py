"""Telemetry persistence and drift tests.

Covers the two things that must not regress:
- both producer schemas normalise into the same (metric, value) samples
- drift is computed from recorded values and refuses to report on too little data
"""

import numpy as np
import pytest

from netmind.mlops import drift as drift_module
from netmind.workers.telemetry_worker import extract_cpu_percent, extract_samples, parse_timestamp


def test_extract_samples_multi_metric_schema():
    payload = {
        "device_id": "router-core-01",
        "timestamp": "2026-11-22T10:00:00+00:00",
        "metrics": {"cpu_usage_percent": 91.5, "memory_usage_percent": 55.0, "label": "x"},
    }
    samples = extract_samples(payload)

    assert ("cpu_usage_percent", 91.5) in samples
    assert ("memory_usage_percent", 55.0) in samples
    # Non-numeric values are not coerced into samples.
    assert all(name != "label" for name, _ in samples)


def test_extract_samples_single_metric_schema():
    payload = {
        "device_id": "edge-switch-01",
        "metric_name": "latency",
        "metric_value": 104.2,
    }
    assert extract_samples(payload) == [("latency", 104.2)]


def test_extract_samples_rejects_bools_and_missing_fields():
    assert extract_samples({"device_id": "d", "metrics": {"flag": True}}) == []
    assert extract_samples({"device_id": "d"}) == []
    assert extract_samples({"metrics": {}}) == []


@pytest.mark.parametrize(
    "payload,expected",
    [
        ({"metrics": {"cpu_utilization": 88.0}}, 88.0),
        ({"metric_name": "cpu_usage_percent", "metric_value": 99.0}, 99.0),
        ({"metrics": {"latency": 12.0}}, 0.0),
        ({}, 0.0),
    ],
)
def test_extract_cpu_percent(payload, expected):
    assert extract_cpu_percent(payload) == expected


def test_parse_timestamp_handles_iso_z_and_garbage():
    assert parse_timestamp("2026-11-22T10:00:00Z").year == 2026
    assert parse_timestamp("2026-11-22T10:00:00+00:00").hour == 10
    # Falls back to now() instead of dropping the sample.
    assert parse_timestamp("not-a-date") is not None
    assert parse_timestamp(None) is not None


# ─── Drift ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_drift_reports_insufficient_data_instead_of_inventing(monkeypatch):
    async def few_samples(*_args, **_kwargs):
        return [1.0, 2.0, 3.0]

    monkeypatch.setattr(drift_module, "_values_in_window", few_samples)

    result = await drift_module.compute_drift(session=None, metric="cpu_usage_percent")

    assert result["status"] == "insufficient_data"
    assert result["detected"] is False
    assert "need at least" in result["detail"]
    # No health row may be written for an inconclusive result.
    assert await drift_module.record_health(session=None, drift=result) is None


@pytest.mark.asyncio
async def test_drift_detects_shifted_distribution(monkeypatch):
    rng = np.random.default_rng(0)
    current = rng.normal(90, 3, 400)   # clearly different mean
    reference = rng.normal(25, 3, 400)

    async def two_calls(_session, _metric, start, end, _device_id):
        two_calls.calls = getattr(two_calls, "calls", 0) + 1
        return reference if two_calls.calls == 1 else current

    monkeypatch.setattr(drift_module, "_values_in_window", two_calls)

    result = await drift_module.compute_drift(session=None, metric="cpu_usage_percent")

    assert result["status"] == "drift_detected"
    assert result["detected"] is True
    assert result["p_value"] < 0.05
    assert result["statistic"] >= drift_module.MIN_KS_STATISTIC


@pytest.mark.asyncio
async def test_drift_stable_for_same_distribution(monkeypatch):
    rng = np.random.default_rng(1)
    reference = rng.normal(25, 5, 400)
    current = rng.normal(25, 5, 400)

    async def two_calls(_session, _metric, start, end, _device_id):
        two_calls.calls = getattr(two_calls, "calls", 0) + 1
        return reference if two_calls.calls == 1 else current

    monkeypatch.setattr(drift_module, "_values_in_window", two_calls)

    result = await drift_module.compute_drift(session=None, metric="cpu_usage_percent")

    assert result["status"] == "stable"
    assert result["detected"] is False
    assert result["p_value"] >= 0.05
