"""
Push real telemetry-shaped messages through Kafka and time the bus.

This measures the event bus, not the whole pipeline: no worker, no database, no model.
It answers one question: how many events per second can this broker take and give back?

Usage:
    python scripts/load_kafka.py --messages 200000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

TOPIC_PREFIX = "netmind.loadtest"


def payload(index: int) -> bytes:
    message = {
        "device_id": f"load-{index % 64}",
        "timestamp": "2026-12-12T00:00:00Z",
        "metrics": {
            "latency_ms": 12.5,
            "packet_loss_percent": 0.01,
            "cpu_utilization": 37.2,
        },
        "sequence": index,
    }
    return json.dumps(message, separators=(",", ":")).encode()


async def main() -> int:
    parser = argparse.ArgumentParser(description="Kafka throughput test.")
    parser.add_argument("--messages", type=int, default=200_000)
    parser.add_argument("--brokers", default="localhost:9093")
    parser.add_argument("--producers", type=int, default=4, help="concurrent producers")
    args = parser.parse_args()

    run_id = uuid.uuid4().hex[:8]
    topic = f"{TOPIC_PREFIX}.{run_id}"
    group = f"loadtest-{run_id}"
    producer = AIOKafkaProducer(
        bootstrap_servers=args.brokers,
        acks=1,
        linger_ms=10,
        compression_type=None,
    )
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=args.brokers,
        group_id=group,
        auto_offset_reset="earliest",
        enable_auto_commit=False,
        max_partition_fetch_bytes=4 * 1024 * 1024,
    )

    await producer.start()
    await consumer.start()

    count = args.messages
    body = payload(0)
    shared = producer

    async def push(start: int, stop: int) -> None:
        for index in range(start, stop):
            await shared.send(topic, payload(index))

    started = time.perf_counter()
    chunk = count // args.producers
    await asyncio.gather(
        *(push(i * chunk, (i + 1) * chunk) for i in range(args.producers)),
        push(chunk * args.producers, count),
    )
    await producer.flush()
    produced = time.perf_counter() - started

    consumed = 0
    received = time.perf_counter()
    while consumed < count:
        batch = await consumer.getmany(timeout_ms=5000)
        if not batch:
            break
        consumed += sum(len(items) for items in batch.values())
    elapsed = time.perf_counter() - received

    await producer.stop()
    await consumer.stop()

    print(f"messages:      {count:,} ({len(body)} bytes each)")
    print(f"produce rate:  {count / produced:,.0f} events/sec")
    print(f"consume rate:  {consumed / elapsed:,.0f} events/sec ({consumed:,} read)")
    return 0 if consumed == count else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
