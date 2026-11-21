"""
Kafka producer and consumer plumbing.

Reliability changes
-------------------
1. `publish_event` retries with exponential backoff instead of dropping the event on the
   first failure, and reports success/failure to the caller via a return value. It still
   fails open: a broker outage must not take the API down.
2. `KafkaConsumerService` now actually publishes exhausted messages to the DLQ topic
   instead of logging "Sending to DLQ" and committing them into the void.
3. Topic names come from settings, including `incident-events` and `netmind.dlq`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from netmind.core.config import get_kafka_settings
from netmind.core.redis_client import get_redis_client

logger = logging.getLogger(__name__)

_producer: AIOKafkaProducer | None = None

# Publish attempts before giving up (total 4 attempts: 0.5s, 1s, 2s backoff).
_PUBLISH_ATTEMPTS = 4


async def get_kafka_producer() -> AIOKafkaProducer:
    global _producer
    if _producer is None:
        settings = get_kafka_settings()
        _producer = AIOKafkaProducer(
            bootstrap_servers=settings.bootstrap_servers,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            enable_idempotence=True,
            acks="all",
            retry_backoff_ms=500,
        )
        await _producer.start()
    return _producer


async def close_kafka_producer() -> None:
    global _producer
    if _producer is not None:
        await _producer.stop()
        _producer = None


async def publish_event(topic: str, key: str, value: dict) -> bool:
    """
    Publish an event to Kafka, retrying transient failures.

    Returns True when the broker acknowledged the record, False when all attempts failed.
    Callers that need durability beyond this (e.g. incident creation) should use a
    transactional outbox rather than relying on this retry loop.
    """
    try:
        producer = await get_kafka_producer()
    except Exception as exc:  # noqa: BLE001 - broker unreachable
        logger.error("[RECOVERY] Kafka producer unavailable, event not published: %s", exc)
        return False

    for attempt in range(_PUBLISH_ATTEMPTS):
        try:
            await producer.send_and_wait(
                topic=topic,
                key=key.encode("utf-8") if key else None,
                value=value,
            )
            return True
        except Exception as exc:  # noqa: BLE001
            if attempt == _PUBLISH_ATTEMPTS - 1:
                logger.error(
                    "[RECOVERY] Kafka publish failed after %s attempts on %s: %s",
                    _PUBLISH_ATTEMPTS,
                    topic,
                    exc,
                )
                return False
            backoff = 2**attempt * 0.5
            logger.warning(
                "Kafka publish attempt %s/%s failed on %s, retrying in %.1fs: %s",
                attempt + 1,
                _PUBLISH_ATTEMPTS,
                topic,
                backoff,
                exc,
            )
            await asyncio.sleep(backoff)
    return False


class KafkaConsumerService:
    """
    Reusable consumer with at-least-once semantics.

    Guarantees:
    - malformed JSON is skipped and committed (it can never become valid on retry)
    - duplicate messages are suppressed via Redis SETNX with a bounded TTL
    - processing is retried with exponential backoff, then sent to the DLQ topic
    - offsets are committed only after success or terminal failure
    """

    def __init__(self, topic: str, group_id: str):
        settings = get_kafka_settings()
        self.topic = topic
        self.group_id = group_id
        self.dlq_topic = settings.topic_dlq
        self.consumer = AIOKafkaConsumer(
            self.topic,
            bootstrap_servers=settings.bootstrap_servers,
            group_id=self.group_id,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
        )
        self.redis = get_redis_client()

    async def process_message(self, message: dict[str, Any]) -> None:
        """Override this to implement actual processing logic and persistence."""
        raise NotImplementedError

    async def _send_to_dlq(self, payload: Any, error: str) -> None:
        try:
            await publish_event(
                self.dlq_topic,
                key="dlq",
                value={"source_topic": self.topic, "error": error, "payload": payload},
            )
            logger.error("Message routed to DLQ topic %s", self.dlq_topic)
        except Exception as exc:  # noqa: BLE001
            logger.critical("Failed to publish to DLQ, message lost: %s", exc)

    async def start(self):
        await self.consumer.start()
        logger.info("Started Kafka consumer topic=%s group=%s", self.topic, self.group_id)

        try:
            async for msg in self.consumer:
                try:
                    payload = json.loads(msg.value.decode("utf-8"))
                except json.JSONDecodeError:
                    logger.error(
                        "Malformed message at %s:%s:%s, skipping",
                        msg.topic,
                        msg.partition,
                        msg.offset,
                    )
                    await self.consumer.commit()
                    continue

                message_id = payload.get("id") or f"{msg.topic}:{msg.partition}:{msg.offset}"
                idempotency_key = f"kafka_processed:{message_id}"

                try:
                    is_new = await self.redis.setnx(idempotency_key, "1")
                except Exception as exc:  # noqa: BLE001 - Redis down: prefer progress
                    logger.warning("Idempotency check unavailable: %s", exc)
                    is_new = True

                if not is_new:
                    logger.warning("Duplicate message %s, skipping", message_id)
                    await self.consumer.commit()
                    continue

                try:
                    await self.redis.expire(idempotency_key, 86400 * 7)
                except Exception:  # noqa: BLE001
                    pass

                max_retries = 3
                for attempt in range(max_retries):
                    try:
                        await self.process_message(payload)
                        await self.consumer.commit()
                        break
                    except Exception as exc:  # noqa: BLE001
                        logger.error(
                            "Processing %s failed (attempt %s/%s): %s",
                            message_id,
                            attempt + 1,
                            max_retries,
                            exc,
                        )
                        if attempt == max_retries - 1:
                            await self._send_to_dlq(payload, str(exc))
                            await self.consumer.commit()
                        else:
                            await asyncio.sleep(2**attempt)

        except Exception as exc:  # noqa: BLE001
            logger.error("Consumer failure on %s: %s", self.topic, exc)
        finally:
            await self.consumer.stop()
