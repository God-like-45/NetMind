"""
Model health and drift endpoints.

Behaviour notes:
- The health endpoint returns exactly what the `model_health` table contains. When it is
  empty it says so (`data_available: false`) instead of returning fabricated metrics.
- `POST /drift/run` computes two-sample Kolmogorov-Smirnov drift over persisted telemetry
  and writes the results to `model_health`, so the values rendered by the UI are measured.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from netmind.api.dependencies import Principal, get_principal, require_operator_or_service
from netmind.db.session import get_db_session
from netmind.mlops.drift import MIN_KS_STATISTIC, MIN_SAMPLES, run_drift_check
from netmind.models.ml import ModelHealth
from netmind.models.telemetry import TelemetrySample

router = APIRouter()


class DriftDetails(BaseModel):
    h0: str
    statistic: float
    p_value: float
    reference_window: str
    current_window: str
    threshold: float
    description: str


class ModelDetailsResponse(BaseModel):
    model_name: str
    version: str
    algorithm: str
    features: List[str]
    training_dataset: str
    evaluation_metrics: dict
    last_trained: Optional[datetime] = None
    last_deployed: Optional[datetime] = None
    inference_latency: Optional[float] = None
    error_rate: Optional[float] = None
    drift_status: str
    drift_details: Optional[DriftDetails] = None
    data_available: bool = True


class DriftResult(BaseModel):
    metric: str
    status: str
    detected: bool
    statistic: Optional[float] = None
    p_value: Optional[float] = None
    reference_samples: int
    current_samples: int
    threshold: float
    detail: Optional[str] = None


@router.get("/models", response_model=List[ModelDetailsResponse])
async def get_models_health(
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
):
    """Return recorded model-health rows, newest first. Absence of data is reported as such."""
    try:
        result = await db.execute(
            select(ModelHealth).order_by(ModelHealth.timestamp.desc()).limit(10)
        )
        records = result.scalars().all()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail="Could not read model health") from exc

    if not records:
        return [
            ModelDetailsResponse(
                model_name="netmind-anomaly-detection",
                version="unknown",
                algorithm="unknown",
                features=[],
                training_dataset="none recorded",
                evaluation_metrics={},
                drift_status="No data",
                data_available=False,
            )
        ]

    models: List[ModelDetailsResponse] = []
    for record in records:
        drift_detected = bool(
            record.ks_p_value is not None
            and record.ks_statistic is not None
            and record.ks_p_value < (record.drift_threshold or 0.05)
            and record.ks_statistic >= MIN_KS_STATISTIC
        )
        models.append(
            ModelDetailsResponse(
                model_name=record.model_name,
                # Surface the monitored metric so the UI can label the row honestly.
                version=f"{record.model_version} ({record.drift_metric})"
                if record.drift_metric
                else record.model_version,
                algorithm="unknown",
                features=[],
                training_dataset="unknown",
                evaluation_metrics={},
                last_trained=record.timestamp,
                last_deployed=None,
                inference_latency=record.inference_latency_avg,
                error_rate=record.error_rate,
                drift_status="Drift Detected" if drift_detected else "Stable",
                drift_details=DriftDetails(
                    h0=record.ks_h0 or "Distributions are the same",
                    statistic=record.ks_statistic or 0.0,
                    p_value=record.ks_p_value or 1.0,
                    reference_window=record.reference_window or "",
                    current_window=record.current_window or "",
                    threshold=record.drift_threshold or 0.05,
                    description="Two-sample Kolmogorov-Smirnov test",
                )
                if record.ks_statistic is not None
                else None,
                data_available=True,
            )
        )
    return models


@router.post("/drift/run", response_model=List[DriftResult])
async def run_drift(
    metric: Optional[str] = Query(
        default=None, description="Single metric to check; omit to check all recorded metrics"
    ),
    device_id: Optional[str] = Query(default=None),
    reference_hours: float = Query(default=1.0, gt=0, le=720),
    current_hours: float = Query(default=0.1, gt=0, le=168),
    persist: bool = Query(default=True),
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(require_operator_or_service),
):
    """
    Run a KS drift check between the current window and the preceding reference window.

    Metrics default to whatever is actually present in `telemetry_samples`, so this works
    for both producers without hardcoding metric names.
    """
    if metric:
        metrics = [metric]
    else:
        result = await db.execute(select(TelemetrySample.metric_name).distinct())
        metrics = sorted(name for (name,) in result.all())

    if not metrics:
        raise HTTPException(
            status_code=409,
            detail="No telemetry recorded yet. Start the simulator/telemetry worker first.",
        )

    try:
        results = await run_drift_check(
            db,
            metrics,
            reference_hours=reference_hours,
            current_hours=current_hours,
            device_id=device_id,
            persist=persist,
        )
    except Exception as exc:  # noqa: BLE001
        await db.rollback()
        raise HTTPException(status_code=500, detail="Drift computation failed") from exc

    return [
        DriftResult(
            metric=r["metric"],
            status=r["status"],
            detected=bool(r.get("detected", False)),
            statistic=r.get("statistic"),
            p_value=r.get("p_value"),
            reference_samples=r["reference_samples"],
            current_samples=r["current_samples"],
            threshold=r["threshold"],
            detail=r.get("detail") or f"minimum {MIN_SAMPLES} samples per window",
        )
        for r in results
    ]
