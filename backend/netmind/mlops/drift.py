"""
Feature drift detection over persisted telemetry.

Method: two-sample Kolmogorov-Smirnov test between a reference window and a current
window, per metric. KS is distribution-free (no normality assumption), works on
continuous values, and its statistic is the maximum gap between the two empirical CDFs.

Interpretation:
- p < alpha (default 0.05) => the current distribution differs from the reference.
- The p-value alone is not sufficient at scale: with tens of thousands of samples,
  trivially small differences become "significant". The KS statistic (effect size) is
  therefore recorded alongside it, and a drift flag requires BOTH conditions.

Results are written to `model_health`, which the /api/v1/models endpoint reads.
Nothing here is fabricated: if there are too few samples in either window, the result is
`insufficient_data` and no row is written.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from scipy.stats import ks_2samp
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from netmind.models.ml import ModelHealth
from netmind.models.telemetry import TelemetrySample

logger = logging.getLogger(__name__)

MODEL_NAME = "netmind-anomaly-detection"
MODEL_VERSION = "live-telemetry"
DEFAULT_ALPHA = 0.05
# KS needs enough points for the ECDF to mean anything. 30 is a floor, not a target.
MIN_SAMPLES = 30
# Minimum effect size for a drift verdict, independent of the p-value.
MIN_KS_STATISTIC = 0.10
MAX_SAMPLES_PER_WINDOW = 5000


async def _values_in_window(
    session: AsyncSession,
    metric: str,
    start: datetime,
    end: datetime,
    device_id: str | None,
) -> list[float]:
    stmt = (
        select(TelemetrySample.metric_value)
        .where(
            TelemetrySample.metric_name == metric,
            TelemetrySample.timestamp >= start,
            TelemetrySample.timestamp < end,
        )
        .order_by(TelemetrySample.timestamp.desc())
        .limit(MAX_SAMPLES_PER_WINDOW)
    )
    if device_id:
        stmt = stmt.where(TelemetrySample.device_id == device_id)

    result = await session.execute(stmt)
    return [float(v) for (v,) in result.all()]


async def compute_drift(
    session: AsyncSession,
    metric: str,
    reference_hours: float = 1.0,
    current_hours: float = 0.1,
    device_id: str | None = None,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """
    Compare the current window against the immediately preceding reference window.

    Windows are adjacent (the reference ends where the current begins), so the comparison
    is against the recent past rather than overlapping itself.

    Defaults are 6 minutes current / 1 hour reference: enough for 30+ samples at demo
    telemetry rates, and short enough that a fresh deployment can produce a real result
    within minutes. Because the windows are adjacent, the reference always needs history
    OLDER than the current window - a 1h/24h split would return `insufficient_data` until
    a day of telemetry existed.
    """
    now = datetime.now(UTC)
    current_start = now - timedelta(hours=current_hours)
    reference_start = current_start - timedelta(hours=reference_hours)

    current = await _values_in_window(session, metric, current_start, now, device_id)
    reference = await _values_in_window(session, metric, reference_start, current_start, device_id)

    base: dict[str, Any] = {
        "metric": metric,
        "device_id": device_id,
        "reference_window": {
            "start": reference_start.isoformat(),
            "end": current_start.isoformat(),
        },
        "current_window": {"start": current_start.isoformat(), "end": now.isoformat()},
        "reference_samples": len(reference),
        "current_samples": len(current),
        "threshold": alpha,
    }

    if len(reference) < MIN_SAMPLES or len(current) < MIN_SAMPLES:
        base.update(
            status="insufficient_data",
            detected=False,
            detail=(
                f"need at least {MIN_SAMPLES} samples per window "
                f"(reference={len(reference)}, current={len(current)})"
            ),
        )
        return base

    result = ks_2samp(reference, current)
    statistic = float(result.statistic)
    p_value = float(result.pvalue)
    detected = bool(p_value < alpha and statistic >= MIN_KS_STATISTIC)

    base.update(
        status="drift_detected" if detected else "stable",
        detected=detected,
        statistic=statistic,
        p_value=p_value,
        mean_reference=float(sum(reference) / len(reference)),
        mean_current=float(sum(current) / len(current)),
    )
    return base


async def record_health(session: AsyncSession, drift: dict[str, Any]) -> ModelHealth | None:
    """Persist a drift result as a model_health row. Returns None for insufficient data."""
    if drift.get("status") == "insufficient_data":
        return None

    reference = drift["reference_window"]
    current = drift["current_window"]

    record = ModelHealth(
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        timestamp=datetime.now(UTC),
        drift_metric=drift["metric"],
        ks_h0=(
            "H0: the distribution of "
            f"'{drift['metric']}' in the current window is the same as the reference window"
        ),
        ks_statistic=drift["statistic"],
        ks_p_value=drift["p_value"],
        reference_window=f"{reference['start']} to {reference['end']}",
        current_window=f"{current['start']} to {current['end']}",
        drift_threshold=drift["threshold"],
    )
    session.add(record)
    return record


async def run_drift_check(
    session: AsyncSession,
    metrics: Iterable[str],
    reference_hours: float = 1.0,
    current_hours: float = 0.1,
    device_id: str | None = None,
    persist: bool = True,
) -> list[dict[str, Any]]:
    """Run drift for each metric and optionally persist the results."""
    results: list[dict[str, Any]] = []
    for metric in metrics:
        drift = await compute_drift(
            session,
            metric,
            reference_hours=reference_hours,
            current_hours=current_hours,
            device_id=device_id,
        )
        if persist:
            record = await record_health(session, drift)
            if record is not None:
                logger.info(
                    "Drift recorded metric=%s statistic=%.4f p=%.4f",
                    metric,
                    drift["statistic"],
                    drift["p_value"],
                )
        results.append(drift)

    if persist:
        await session.commit()
    return results
