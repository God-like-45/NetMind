"""
Telemetry consumer: persists metric samples, then asks the anomaly model for a verdict.

Detection order:
  1. The Isolation Forest registered in MLflow (`netmind.ml.detector`).
  2. The fixed CPU rule, used only when the model cannot load or the recent history is
     too thin to build its features. The incident records which path fired.

Producer: `data/synthetic/generator.py` sends one message per device per tick with a
`metrics` object. Samples are normalised into individual `telemetry_samples` rows, so
device metrics and drift are computed from recorded history rather than inferred from the
latest incident.

Write path: one row per metric observation. At demo volume (4 devices every 2s) that is a
few inserts per second. Batch inserts via `insert().values()` are the next step if the
sample rate grows.
"""

import asyncio
import json
import logging
import os
from datetime import UTC, datetime

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Force localhost for DB when running on host BEFORE loading imports that read env
os.environ["POSTGRES_HOST"] = "localhost"

load_dotenv(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.env")))

from netmind.core.config import get_kafka_settings  # noqa: E402
from netmind.db.session import get_session_factory, init_db  # noqa: E402
from netmind.ml.detector import Detection, build_features, get_detector  # noqa: E402
from netmind.models.incident import Incident, IncidentStatus  # noqa: E402
from netmind.models.telemetry import TelemetrySample  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("telemetry_worker")

# Fallback rule. Used only when the model cannot answer.
CPU_THRESHOLD = 80.0
CRITICAL_THRESHOLD = 95.0

# Consecutive anomalous readings needed to open an incident. One reading is too easy to
# trip on a transient; two in a row cuts the false-alarm rate roughly quadratically and
# costs 2 seconds of detection delay at the demo cadence.
CONFIRMATIONS_REQUIRED = 2

_CPU_METRIC_NAMES = {"cpu_usage_percent", "cpu_utilization", "cpu_percent"}


def parse_timestamp(value: object) -> datetime:
    """Parse the producer timestamp, falling back to now() rather than dropping the sample."""
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    if isinstance(value, datetime):
        return value
    return datetime.now(UTC)


def extract_samples(payload: dict) -> list[tuple[str, float]]:
    """
    Normalise either producer schema into (metric_name, value) pairs.

    A multi-metric message yields several samples; a single-metric message yields one.
    Non-numeric values are ignored rather than coerced.
    """
    metrics = payload.get("metrics")
    if isinstance(metrics, dict):
        return [
            (str(name), float(value))
            for name, value in metrics.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        ]

    name = payload.get("metric_name")
    value = payload.get("metric_value")
    if name and isinstance(value, (int, float)) and not isinstance(value, bool):
        return [(str(name), float(value))]
    return []


def extract_cpu_percent(payload: dict) -> float:
    """Return the CPU observation in a message, or 0.0 when it carries no CPU metric."""
    for name, value in extract_samples(payload):
        if name in _CPU_METRIC_NAMES:
            return value
    return 0.0


async def persist_samples(
    session: AsyncSession, payload: dict, samples: list[tuple[str, float]]
) -> None:
    """Store every observation for this message."""
    device_id = payload.get("device_id")
    if not device_id or not samples:
        return

    observed_at = parse_timestamp(payload.get("timestamp"))
    interface_id = payload.get("interface_id")

    session.add_all(
        [
            TelemetrySample(
                timestamp=observed_at,
                device_id=device_id,
                interface_id=interface_id,
                metric_name=name,
                metric_value=value,
            )
            for name, value in samples
        ]
    )
    await session.commit()


async def load_recent_samples(
    session: AsyncSession, device_id: str, limit: int = 60
) -> list[tuple[str, float]]:
    """Newest-first metric values for one device, used to build the model features."""
    result = await session.execute(
        select(TelemetrySample.metric_name, TelemetrySample.metric_value)
        .where(TelemetrySample.device_id == device_id)
        .order_by(TelemetrySample.timestamp.desc())
        .limit(limit)
    )
    return [(str(name), float(value)) for name, value in result.all()]


def model_signal(detection: Detection | None, payload: dict) -> dict | None:
    """Incident fields from a model verdict, or None when the model saw nothing wrong."""
    if detection is None or not detection.is_anomaly:
        return None

    device_id = payload.get("device_id")
    return {
        "title": f"Anomaly detected on {device_id}",
        "description": (
            f"{detection.detector} scored this device {detection.score:.3f} "
            f"(confidence {detection.confidence:.2f})."
        ),
        "severity": "CRITICAL" if detection.confidence >= 0.9 else "HIGH",
        "confidence": detection.confidence,
        "model_version": detection.version,
        "features": detection.features,
        "triggering_metric": "cpu_utilization",
        "observed_value": detection.features["cpu_utilization"],
        "correlation_id": (
            f"{detection.detector}-{device_id}-{str(payload.get('timestamp'))[:16]}"
        ),
    }


def threshold_signal(payload: dict) -> dict | None:
    """Fallback rule: CPU above the fixed limit opens an incident."""
    cpu = extract_cpu_percent(payload)
    if cpu <= CPU_THRESHOLD:
        return None

    device_id = payload.get("device_id")
    return {
        "title": f"High CPU Usage Detected on {device_id}",
        "description": (f"Fallback rule caught CPU at {cpu}% (model unavailable)."),
        "severity": "CRITICAL" if cpu > CRITICAL_THRESHOLD else "HIGH",
        # Rule match, not a calibrated model probability.
        "confidence": min(1.0, round(cpu / 100.0, 2)),
        "model_version": "threshold-fallback",
        "features": payload.get("metrics") or payload,
        "triggering_metric": "cpu_usage_percent",
        "observed_value": cpu,
        "correlation_id": f"high-cpu-{device_id}-{str(payload.get('timestamp'))[:16]}",
    }


async def process_telemetry() -> None:
    await init_db()
    settings = get_kafka_settings()
    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9093")

    consumer = AIOKafkaConsumer(
        settings.topic_telemetry,
        bootstrap_servers=bootstrap_servers,
        group_id="telemetry-worker-group",
        auto_offset_reset="latest",
    )

    producer = AIOKafkaProducer(
        bootstrap_servers=bootstrap_servers,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
    )

    await consumer.start()
    await producer.start()
    detector = get_detector()
    streak: dict[str, int] = {}
    logger.info(
        "Telemetry worker started on %s (model %s)",
        settings.topic_telemetry,
        "loaded" if detector.available else "unavailable, threshold fallback",
    )

    try:
        async for msg in consumer:
            try:
                payload = json.loads(msg.value.decode("utf-8"))
            except json.JSONDecodeError:
                logger.error("Malformed telemetry at %s:%s, skipping", msg.partition, msg.offset)
                continue

            device_id = payload.get("device_id")
            if not device_id:
                logger.warning("Telemetry without device_id, skipping")
                continue

            samples = extract_samples(payload)

            # 1. Persist before evaluating: a detection failure must not lose the sample.
            try:
                async with get_session_factory()() as session:
                    await persist_samples(session, payload, samples)
            except Exception as exc:
                logger.error("Failed to persist telemetry for %s: %s", device_id, exc)

            # 2. Ask the model. The rule runs only when the model cannot answer.
            detection: Detection | None = None
            try:
                async with get_session_factory()() as session:
                    history = await load_recent_samples(session, device_id)
                features = build_features(history)
                if features is not None:
                    detection = detector.score(features)
            except Exception as exc:
                logger.warning("Anomaly scoring failed for %s: %s", device_id, exc)

            signal = model_signal(detection, payload)
            if detection is None:
                signal = threshold_signal(payload)
            if signal is None:
                streak[device_id] = 0
                continue

            streak[device_id] = streak.get(device_id, 0) + 1
            if streak[device_id] < CONFIRMATIONS_REQUIRED:
                logger.info(
                    "Anomaly on %s not confirmed yet (%d/%d)",
                    device_id,
                    streak[device_id],
                    CONFIRMATIONS_REQUIRED,
                )
                continue
            streak[device_id] = 0

            logger.warning("ANOMALY: %s via %s", device_id, signal["model_version"])

            async with get_session_factory()() as session:
                incident = Incident(
                    entity_id=device_id,
                    entity_type="router/switch",
                    title=signal["title"],
                    description=signal["description"],
                    status=IncidentStatus.DETECTED,
                    severity=signal["severity"],
                    confidence=signal["confidence"],
                    model_version=signal["model_version"],
                    features=signal["features"],
                    triggering_metric=signal["triggering_metric"],
                    observed_value=signal["observed_value"],
                    correlation_id=signal["correlation_id"],
                )
                session.add(incident)
                try:
                    await session.commit()
                except Exception as db_err:  # IntegrityError on the unique correlation_id
                    await session.rollback()
                    logger.debug(
                        "Incident already exists for %s: %s",
                        signal["correlation_id"],
                        db_err,
                    )
                    continue

                logger.info("Incident saved: %s", incident.id)
                try:
                    await producer.send_and_wait(
                        settings.topic_incident_events,
                        {"action": "created", "incident_id": incident.id},
                    )
                except Exception as pub_err:
                    logger.error(
                        "Incident %s created but event not published: %s",
                        incident.id,
                        pub_err,
                    )
    finally:
        await consumer.stop()
        await producer.stop()


if __name__ == "__main__":
    asyncio.run(process_telemetry())
