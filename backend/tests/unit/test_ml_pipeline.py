from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# These tests use the synchronous FastAPI TestClient from conftest, so calls are not
# awaited. Routes live under /api/v1/predictions.

ANOMALY_URL = "/api/v1/predictions/anomaly"
RISK_URL = "/api/v1/predictions/failure-risk"


@pytest.fixture(autouse=True)
def _authenticate_requests(client):
    """Inference endpoints require an operator or a trusted service."""
    from netmind.api.dependencies import Principal, require_operator_or_service

    client.app.dependency_overrides[require_operator_or_service] = lambda: Principal(
        roles=["ADMIN"], user=None, is_service=True
    )
    yield
    client.app.dependency_overrides.clear()


@pytest.fixture
def mock_model():
    model = MagicMock()
    model.score_samples.return_value = [-0.8]
    model.predict.return_value = [-1]
    model.predict_proba.return_value = [[0.2, 0.8]]
    return model


@pytest.fixture
def mock_registry(mock_model):
    """Patch the loader so the endpoint sees a promoted model version."""
    with patch("netmind.api.v1.endpoints.predictions.get_model_loader") as factory:
        loader = MagicMock()
        loader.get_registered_version.return_value = MagicMock(version="3", run_id="run-abc")
        loader.get_model_by_run_id.return_value = mock_model
        factory.return_value = loader
        yield loader


def test_anomaly_scoring_and_api_response(mock_registry, client):
    req_data = {
        "entity_id": "device_123",
        "entity_type": "device",
        "features": {"rolling_mean_latency": 120.5, "packet_loss": 0.01},
    }

    response = client.post(ANOMALY_URL, json=req_data)

    assert response.status_code == 200
    data = response.json()
    assert data["entity_id"] == "device_123"
    assert data["anomaly_score"] == 0.8  # mock score_samples returns -0.8
    assert data["detector"] == "isolation_forest"
    assert data["detector_version"] == "3"
    assert "anomaly_id" in data


def test_model_unavailable_is_reported_not_invented(client):
    with patch("netmind.api.v1.endpoints.predictions.get_model_loader") as factory:
        factory.side_effect = Exception("MLflow not available")

        req_data = {
            "entity_id": "device_123",
            "entity_type": "device",
            "features": {"rolling_mean_latency": 160.0},
        }

        response = client.post(ANOMALY_URL, json=req_data)

    assert response.status_code == 200
    data = response.json()
    # No model, no invented score: the response says so.
    assert data["detector"] == "unavailable"
    assert data["anomaly_score"] == 0.0


def test_prediction_persistence(mock_registry, client):
    req_data = {
        "entity_id": "device_abc",
        "entity_type": "device",
        "features": {"rolling_mean_latency": 50.0},
    }

    response = client.post(RISK_URL, json=req_data)

    assert response.status_code == 200
    data = response.json()
    assert data["prediction"] == 1
    assert data["probability"] == 0.8
    assert "prediction_id" in data


def test_invalid_telemetry_missing_features(client):
    req_data = {"entity_id": "device_123", "entity_type": "device"}
    response = client.post(ANOMALY_URL, json=req_data)
    assert response.status_code == 422


def test_inference_failure_reports_unavailable(mock_registry, mock_model, client):
    mock_model.score_samples.side_effect = Exception("Runtime error during inference")

    req_data = {"entity_id": "device_err", "entity_type": "device", "features": {"f1": 1}}

    response = client.post(ANOMALY_URL, json=req_data)

    assert response.status_code == 200
    assert response.json()["detector"] == "unavailable"
    assert response.json()["detector_version"] == "unavailable"


def test_feature_generation():
    from netmind.schemas.prediction import PredictionRequest

    req = PredictionRequest(
        entity_id="test", entity_type="device", features={"latency": 100, "cpu": 50}
    )
    df = pd.DataFrame([req.features])
    assert "latency" in df.columns
    assert df["latency"].iloc[0] == 100
