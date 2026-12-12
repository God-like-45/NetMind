"""
Model-first anomaly detection for live telemetry.

Two checks run on every reading:

1. A per-metric z-score against that metric's normal baseline. One extreme value is enough
   to fire. This is what catches a packet-loss spike, which the joint model dilutes.
2. The Isolation Forest score for combinations that look odd together.

The thresholds come from `scripts/train_model.py`, which logs them next to the model, so
the live detector uses the same operating point that was measured on the hold-out set.
When the model or its config cannot be loaded, the worker falls back to the CPU rule.

Feature order is fixed and must match training:
    latency, packet_loss_log, cpu_utilization, rolling_mean_latency, rolling_z_score_cpu

Confidence is the negated Isolation Forest score clamped to 0..1. It is monotone, not
calibrated: a higher number means "more unlike normal", not "a probability of failure".
"""

from __future__ import annotations

import logging
import math
import os
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

MODEL_NAME = "netmind-anomaly-detection"
RUN_NAME = "Isolation Forest"
ARTIFACT_PATH = "isolation_forest"
CONFIG_ARTIFACT = "detector_config.json"
# Registry entry point. The alias wins; the stage is the fallback for older servers.
REGISTRY_ALIAS = os.getenv("MLFLOW_MODEL_ALIAS", "champion")
REGISTRY_STAGE = os.getenv("MLFLOW_MODEL_STAGE", "Production")

FEATURES = (
    "latency",
    "packet_loss_log",
    "cpu_utilization",
    "rolling_mean_latency",
    "rolling_z_score_cpu",
)

CPU_NAMES = ("cpu_utilization", "cpu_usage_percent", "cpu_percent")
LATENCY_NAMES = ("latency_ms", "latency")
LOSS_NAMES = ("packet_loss_percent", "packet_loss")

# Enough points for a z-score to mean something, and the window used for it.
MIN_HISTORY = 5
WINDOW = 10

# Used only when the config artifact is missing. Matches the training default.
DEFAULT_Z_LIMIT = 4.0


@dataclass(frozen=True)
class Detection:
    """One model verdict for one device."""

    is_anomaly: bool
    score: float
    confidence: float
    detector: str
    version: str
    features: dict[str, float]
    reason: str = ""


def _series(samples: Iterable[tuple[str, float]], names: tuple[str, ...]) -> list[float]:
    """Values for the first matching metric name, newest first."""
    return [float(value) for name, value in samples if name in names]


def build_features(samples: Iterable[tuple[str, float]]) -> dict[str, float] | None:
    """
    Build the model's feature vector from recent samples, newest first.

    Returns None when a required metric is missing or the history is too short. The caller
    then uses the threshold fallback instead of scoring on invented values.
    """
    samples = list(samples)
    cpu = _series(samples, CPU_NAMES)
    latency = _series(samples, LATENCY_NAMES)
    loss = _series(samples, LOSS_NAMES)

    if not cpu or not latency or not loss:
        return None
    if len(cpu) < MIN_HISTORY or len(latency) < MIN_HISTORY:
        return None

    cpu_window = cpu[:WINDOW]
    mean = statistics.fmean(cpu_window)
    stdev = statistics.pstdev(cpu_window)
    z_score = 0.0 if stdev == 0 else (cpu[0] - mean) / stdev

    return {
        "latency": latency[0],
        # Logarithmic scale: 0.01 normal versus 5.0 failing is a ratio, not a distance.
        "packet_loss_log": math.log1p(max(loss[0], 0.0)),
        "cpu_utilization": cpu[0],
        "rolling_mean_latency": statistics.fmean(latency[:WINDOW]),
        "rolling_z_score_cpu": z_score,
    }


class TelemetryAnomalyDetector:
    """Lazy loader and scorer for the registered detector and its thresholds."""

    def __init__(self) -> None:
        self._model = None
        self._config: dict[str, Any] = {}
        self._load_attempted = False
        self._load_error: str | None = None

    def _load(self) -> Any:
        if self._load_attempted:
            return self._model
        self._load_attempted = True
        try:
            from netmind.ml.loader import get_model_loader

            loader = get_model_loader()
            model, version = loader.load_registered_model(
                MODEL_NAME, alias=REGISTRY_ALIAS, stage=REGISTRY_STAGE
            )
            self._model = model
            try:
                self._config = loader.load_run_dict(version.run_id, CONFIG_ARTIFACT)
            except Exception as exc:  # thresholds are optional
                logger.warning("Detector config missing, using defaults: %s", exc)
                self._config = {}

            logger.info(
                "Anomaly detector loaded from registry: %s v%s (run %s)",
                MODEL_NAME,
                version.version,
                version.run_id,
            )
        except Exception as exc:  # any load failure means fallback
            self._load_error = str(exc)
            logger.warning("Anomaly model unavailable, threshold fallback active: %s", exc)
        return self._model

    @property
    def available(self) -> bool:
        return self._load() is not None

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def _z_scores(self, features: dict[str, float]) -> list[tuple[str, float]]:
        """z-score divided by that metric's learned limit, per feature."""
        means = self._config.get("baseline_mean") or {}
        stds = self._config.get("baseline_std") or {}
        limits = self._config.get("z_limits") or {}
        default_limit = float(self._config.get("z_limit", DEFAULT_Z_LIMIT))
        scored: list[tuple[str, float]] = []
        for name in FEATURES:
            mean = float(means.get(name, 0.0))
            std = float(stds.get(name, 0.0))
            limit = float(limits.get(name, default_limit))
            if std <= 0 or limit <= 0:
                continue
            scored.append((name, abs((features[name] - mean) / std) / limit))
        return scored

    def score(self, features: dict[str, float]) -> Detection | None:
        """Score one feature vector. Returns None when the model cannot answer."""
        model = self._load()
        if model is None:
            return None

        try:
            import pandas as pd

            frame = pd.DataFrame([{name: features[name] for name in FEATURES}])
            forest_score = -float(model.score_samples(frame.to_numpy())[0])
        except Exception as exc:  # a bad model must not stop the worker
            logger.warning("Anomaly scoring failed: %s", exc)
            return None

        z_scores = self._z_scores(features)
        score_threshold = self._config.get("score_threshold")

        worst = max(z_scores, key=lambda item: item[1], default=("", 0.0))
        univariate = worst[1] >= 1.0

        if score_threshold is None:
            # No calibrated threshold: trust the model's own prediction.
            joint = bool(model.predict(frame.to_numpy())[0] == -1)
        else:
            joint = forest_score >= float(score_threshold)

        is_anomaly = univariate or joint
        reason = ""
        if univariate:
            reason = f"{worst[0]} at {worst[1]:.1f}x its limit"
        elif joint:
            reason = f"forest score={forest_score:.3f}"

        return Detection(
            is_anomaly=is_anomaly,
            score=forest_score,
            confidence=min(1.0, max(0.0, forest_score)),
            detector="isolation_forest+zscore",
            version=str(self._config.get("version", "latest")),
            features=features,
            reason=reason,
        )


_detector: TelemetryAnomalyDetector | None = None


def get_detector() -> TelemetryAnomalyDetector:
    """Process-wide detector so the model is loaded once."""
    global _detector
    if _detector is None:
        _detector = TelemetryAnomalyDetector()
    return _detector
