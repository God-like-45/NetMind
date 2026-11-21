"""
Telemetry consumer: persists metric samples and evaluates the incident rule.

Schema tolerance: the repo contains two producers with different payload shapes:
  - data/synthetic/generator.py      -> {"device_id", "metrics": {"cpu_usage_percent": ...}}
  - netmind/simulator/generator.py   -> {"device_id", "metric_name": "...", "metric_value": ...}
Both are normalised here into individual `telemetry_samples` rows, so device metrics and
drift are computed from recorded history rather than inferred from the latest incident.

Write path: one row per metric observation. At demo volume (4 devices every 2s) that is a
few inserts per second. Batch inserts via `insert().values()` are the next step if the
sample rate grows.
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from dotenv import load_dotenv

# Force localhost for DB when running on host BEFORE loading imports that read env
os.environ["POSTGRES_HOST"] = "localhost"

load_dotenv(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.env")))

from netmind.core.config import get_kafka_settings
from netmind.db.session import get_session_factory, init_db
from netmind.models.incident import Incident, IncidentStatus
from netmind.models.telemetry import TelemetrySample

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("telemetry_worker")

CPU_THRESHOLD = 80.0
CRITICAL_THRESHOLD = 95.0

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
    return datetime.now(timezone.utc)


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
    session, payload: dict, samples: list[tuple[str, float]]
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


async def process_telemetry():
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
    logger.info("Telemetry worker started on %s", settings.topic_telemetry)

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
            except Exception as exc:  # noqa: BLE001
                logger.error("Failed to persist telemetry for %s: %s", device_id, exc)

            # 2. Evaluate the incident rule.
            cpu = extract_cpu_percent(payload)
            if cpu <= CPU_THRESHOLD:
                continue

            logger.warning("ANOMALY: %s CPU at %s%%", device_id, cpu)

            # Deterministic, minute-bucketed key: the unique index on incidents.correlation_id
            # is what makes redelivery safe.
            correlation_id = f"high-cpu-{device_id}-{str(payload.get('timestamp'))[:16]}"

            async with get_session_factory()() as session:
                incident = Incident(
                    entity_id=device_id,
                    entity_type="router/switch",
                    title=f"High CPU Usage Detected on {device_id}",
                    description=f"Automated anomaly detection caught CPU spike at {cpu}%.",
                    status=IncidentStatus.DETECTED,
                    severity="CRITICAL" if cpu > CRITICAL_THRESHOLD else "HIGH",
                    # Rule match, not a calibrated model probability.
                    confidence=min(1.0, round(cpu / 100.0, 2)),
                    features=payload.get("metrics") or payload,
                    correlation_id=correlation_id,
                )
                session.add(incident)
                try:
                    await session.commit()
                except Exception as db_err:  # IntegrityError on the unique correlation_id
                    await session.rollback()
                    logger.debug("Incident already exists for %s: %s", correlation_id, db_err)
                    continue

                logger.info("Incident saved: %s", incident.id)
                try:
                    await producer.send_and_wait(
                        settings.topic_incident_events,
                        {"action": "created", "incident_id": incident.id},
                    )
                except Exception as pub_err:  # noqa: BLE001
                    logger.error("Incident %s created but event not published: %s", incident.id, pub_err)
    finally:
        await consumer.stop()
        await producer.stop()


if __name__ == "__main__":
    asyncio.run(process_telemetry())
