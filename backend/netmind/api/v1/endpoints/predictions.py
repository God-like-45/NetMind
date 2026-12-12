"""Prediction endpoints backed by the MLflow Model Registry.

Both endpoints read the promoted detector (`champion` alias). The artifact path under
that run decides which model is loaded: the Isolation Forest for anomaly scores and the
HistGradientBoosting model for failure risk.

When the registry cannot be reached there is no model to score with. The response then
says so (`detector="unavailable"`, score 0.0). It no longer invents a score from a
hardcoded latency cutoff, because that hid the outage and produced numbers nobody could
trace back to a model.
"""

import logging
import os
import time

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from netmind.api.dependencies import Principal, require_operator_or_service
from netmind.db.session import get_db_session
from netmind.ml.loader import get_model_loader
from netmind.models.ml import AnomalyDetection, Prediction
from netmind.schemas.prediction import AnomalyResponse, PredictionRequest, PredictionResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/predictions", tags=["predictions"])

MODEL_NAME = "netmind-anomaly-detection"
MODEL_ALIAS = os.getenv("MLFLOW_MODEL_ALIAS", "champion")
MODEL_STAGE = os.getenv("MLFLOW_MODEL_STAGE", "Production")
ANOMALY_ARTIFACT = "isolation_forest"
RISK_ARTIFACT = "xgboost_baseline"


def _registered_model(artifact_path: str):
    """Load one artifact from the promoted model version."""
    loader = get_model_loader()
    version = loader.get_registered_version(MODEL_NAME, MODEL_ALIAS, MODEL_STAGE)
    if version is None:
        raise RuntimeError(f"{MODEL_NAME} has no alias {MODEL_ALIAS!r} or stage {MODEL_STAGE!r}")
    model = loader.get_model_by_run_id(version.run_id, artifact_path)
    return model, version


def get_anomaly_score(features: dict) -> tuple[float, str, str, float]:
    start_time = time.time()
    try:
        model, version = _registered_model(ANOMALY_ARTIFACT)
        score = -float(model.score_samples(pd.DataFrame([features]))[0])
        latency = (time.time() - start_time) * 1000
        return score, "isolation_forest", str(version.version), latency
    except Exception as e:
        logger.warning("Anomaly model unavailable: %s", e)
        latency = (time.time() - start_time) * 1000
        return 0.0, "unavailable", "unavailable", latency


def get_failure_risk(features: dict) -> tuple[int, float, str, str, float]:
    start_time = time.time()
    try:
        model, version = _registered_model(RISK_ARTIFACT)
        prob = float(model.predict_proba(pd.DataFrame([features]))[0][1])
        latency = (time.time() - start_time) * 1000
        return int(prob > 0.5), prob, "hist_gradient_boosting", str(version.version), latency
    except Exception as e:
        logger.warning("Failure-risk model unavailable: %s", e)
        latency = (time.time() - start_time) * 1000
        return 0, 0.0, "unavailable", "unavailable", latency


@router.post("/anomaly", response_model=AnomalyResponse)
async def predict_anomaly(
    req: PredictionRequest,
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(require_operator_or_service),
):
    try:
        score, model_name, version, _latency = get_anomaly_score(req.features)

        metric = "unknown"
        observed_value = 0.0
        if "rolling_mean_latency" in req.features:
            metric = "latency"
            observed_value = req.features["rolling_mean_latency"]
        elif "rolling_z_score_cpu" in req.features:
            metric = "cpu"
            observed_value = req.features["rolling_z_score_cpu"]

        threshold = 0.5

        anomaly = AnomalyDetection(
            device_id=req.entity_id,
            timestamp=req.timestamp,
            metric=metric,
            observed_value=observed_value,
            anomaly_score=score,
            threshold=threshold,
            detector=model_name,
            detector_version=version,
        )
        db.add(anomaly)
        await db.commit()

        return AnomalyResponse(
            anomaly_id=anomaly.anomaly_id,
            entity_id=req.entity_id,
            entity_type=req.entity_type,
            timestamp=req.timestamp,
            metric=metric,
            observed_value=observed_value,
            anomaly_score=score,
            threshold=threshold,
            detector=model_name,
            detector_version=version,
            important_features=req.features,
        )
    except Exception as e:
        logger.error(f"Anomaly prediction failed: {e}")
        await db.rollback()
        raise HTTPException(status_code=500, detail="Prediction failed") from e


@router.post("/failure-risk", response_model=PredictionResponse)
async def predict_failure_risk(
    req: PredictionRequest,
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(require_operator_or_service),
):
    try:
        pred, prob, model_name, version, latency = get_failure_risk(req.features)

        prediction = Prediction(
            device_id=req.entity_id,
            timestamp=req.timestamp,
            model_name=model_name,
            model_version=version,
            feature_version="1.0",
            prediction=pred,
            probability=prob,
            inference_latency=latency,
            input_window="10m",
        )
        db.add(prediction)
        await db.commit()

        return PredictionResponse(
            prediction_id=prediction.prediction_id,
            entity_id=req.entity_id,
            entity_type=req.entity_type,
            timestamp=req.timestamp,
            prediction=pred,
            probability=prob,
            inference_latency=latency,
            model_name=model_name,
            model_version=version,
            feature_version="1.0",
            input_window="10m",
            important_features=req.features,
        )
    except Exception as e:
        logger.error(f"Failure risk prediction failed: {e}")
        await db.rollback()
        raise HTTPException(status_code=500, detail="Prediction failed") from e
