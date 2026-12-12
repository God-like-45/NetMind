from datetime import datetime

from pydantic import BaseModel, Field


class PredictionRequest(BaseModel):
    entity_id: str = Field(..., description="ID of the device, link, or interface")
    entity_type: str = Field(..., description="Type of the entity, e.g., 'device'")
    features: dict[str, float] = Field(..., description="Feature map for inference")
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class PredictionResponse(BaseModel):
    prediction_id: str = Field(..., description="Unique ID for the prediction")
    entity_id: str
    entity_type: str
    timestamp: datetime
    prediction: int = Field(..., description="1 for anomaly/failure, 0 for normal")
    probability: float | None = Field(None, description="Calibrated probability if applicable")
    inference_latency: float | None = Field(None, description="Inference latency in milliseconds")
    model_name: str
    model_version: str
    feature_version: str | None = None
    input_window: str | None = None
    important_features: dict[str, float] | None = None


class AnomalyResponse(BaseModel):
    anomaly_id: str = Field(..., description="Unique ID for the anomaly detection")
    entity_id: str
    entity_type: str
    timestamp: datetime
    metric: str
    observed_value: float
    expected_value: float | None = None
    anomaly_score: float = Field(..., description="Raw anomaly score (e.g., from Isolation Forest)")
    threshold: float
    detector: str
    detector_version: str
    important_features: dict[str, float] | None = None


class ForecastingResponse(BaseModel):
    forecast_id: str = Field(..., description="Unique ID for the forecast")
    entity_id: str
    entity_type: str
    timestamp: datetime
    metric: str
    forecast: float
    prediction_interval_lower: float | None = None
    prediction_interval_upper: float | None = None
    forecast_horizon: str
    model_name: str
    model_version: str
