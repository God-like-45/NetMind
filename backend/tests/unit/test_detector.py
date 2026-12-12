"""Detector tests: feature building and the fallback contract.

The worker must never score on invented values. These tests pin that down: missing metrics
or a short history return None, so the caller uses the rule instead.
"""

import pytest
from netmind.ml.detector import TelemetryAnomalyDetector, build_features


def _samples(cpu: float = 25.0, latency: float = 10.0, loss: float = 0.01, n: int = 10):
    samples: list[tuple[str, float]] = []
    for _ in range(n):
        samples.append(("cpu_usage_percent", cpu))
        samples.append(("latency_ms", latency))
        samples.append(("packet_loss_percent", loss))
    return samples


def test_missing_latency_returns_none() -> None:
    assert build_features([("cpu_usage_percent", 25.0)] * 10) is None


def test_short_history_returns_none() -> None:
    assert build_features(_samples(n=3)) is None


def test_features_match_training_order() -> None:
    features = build_features(_samples())
    assert features is not None
    assert list(features) == [
        "latency",
        "packet_loss_log",
        "cpu_utilization",
        "rolling_mean_latency",
        "rolling_z_score_cpu",
    ]
    assert features["cpu_utilization"] == 25.0
    # 0.01 is stored on a log scale: log1p(0.01) ~= 0.00995
    assert features["packet_loss_log"] == pytest.approx(0.00995, abs=1e-4)
    assert features["rolling_mean_latency"] == 10.0
    # Constant CPU has no spread, so the z-score is defined as zero rather than a divide-by-zero.
    assert features["rolling_z_score_cpu"] == 0.0


def test_z_score_reacts_to_a_spike() -> None:
    samples = [("cpu_usage_percent", 95.0), *_samples(cpu=25.0, n=10)]
    features = build_features(samples)
    assert features is not None
    assert features["cpu_utilization"] == 95.0
    assert features["rolling_z_score_cpu"] > 1.0


def test_score_returns_none_without_a_model(monkeypatch) -> None:
    detector = TelemetryAnomalyDetector()
    monkeypatch.setattr(detector, "_load", lambda: None)

    result = detector.score(
        {
            "latency": 10.0,
            "packet_loss_log": 0.01,
            "cpu_utilization": 25.0,
            "rolling_mean_latency": 10.0,
            "rolling_z_score_cpu": 0.0,
        }
    )
    assert result is None
