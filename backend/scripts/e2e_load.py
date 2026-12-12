"""
End-to-end test: Kafka -> telemetry worker -> Postgres.

Sends telemetry messages, then waits until the worker has written them. Reports:

1. events/sec through the worker (produce time and persist time);
2. fault-to-alert latency: two high-CPU messages for one device, then the time until its
   incident row appears.

Rows created here use the device prefix `e2e-` and are deleted at the end unless
`--keep` is passed.

Usage:
    python scripts/e2e_load.py --messages 1000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
import uuid
from pathlib import Path

sys_path = Path(__file__).resolve().parents[1]
import sys  # noqa: E402

sys.path.append(str(sys_path))

import asyncpg  # noqa: E402
from aiokafka import AIOKafkaProducer  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv(sys_path.parent / ".env")

TOPIC = os.getenv("KAFKA_TOPIC_TELEMETRY", "netmind.telemetry")


def dsn() -> str:
    return (
        f"postgresql://{os.getenv('POSTGRES_USER', 'netmind')}:"
        f"{os.getenv('POSTGRES_PASSWORD', '')}@"
        f"{os.getenv('E2E_POSTGRES_HOST', 'localhost')}:"
        f"{os.getenv('POSTGRES_PORT', '5432')}/{os.getenv('POSTGRES_DB', 'netmind')}"
    )


def message(device: str, cpu: float, ts: str) -> bytes:
    return json.dumps(
        {
            "device_id": device,
            "timestamp": ts,
            "metrics": {
                "latency_ms": 12.0,
                "packet_loss_percent": 0.0,
                "cpu_utilization": cpu,
            },
        }
    ).encode()


async def wait_for_rows(conn: asyncpg.Connection, pattern: str, target: int, timeout: float):
    started = time.perf_counter()
    while time.perf_counter() - started < timeout:
        count = await conn.fetchval(
            "SELECT count(*) FROM telemetry_samples WHERE device_id LIKE $1", pattern
        )
        if count >= target:
            return count, time.perf_counter() - started
        await asyncio.sleep(0.2)
    return 0, time.perf_counter() - started


async def main() -> int:
    parser = argparse.ArgumentParser(description="End-to-end Kafka -> worker -> Postgres test.")
    parser.add_argument("--messages", type=int, default=1000)
    parser.add_argument("--brokers", default="localhost:9093")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--keep", action="store_true", help="keep the test rows")
    args = parser.parse_args()

    run = uuid.uuid4().hex[:6]
    batch_prefix = f"e2e-{run}-"
    fault_device = f"e2e-fault-{run}"
    conn = await asyncpg.connect(dsn())

    producer = AIOKafkaProducer(bootstrap_servers=args.brokers, linger_ms=5)
    await producer.start()

    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    started = time.perf_counter()
    for index in range(args.messages):
        await producer.send(
            TOPIC, message(f"{batch_prefix}{index % 50:02d}", 10.0, stamp), key=b"e2e"
        )
    await producer.flush()
    produced = time.perf_counter() - started

    expected = args.messages * 3  # three metrics per message
    rows, waited = await wait_for_rows(conn, f"{batch_prefix}%", expected, args.timeout)
    stored_rate = expected / waited if waited else 0.0

    print(f"produced:        {args.messages:,} messages in {produced:.2f} s "
          f"({args.messages / produced:,.0f} events/sec)")
    print(f"worker stored:   {rows:,} of {expected:,} rows in {waited:.2f} s "
          f"({stored_rate:,.0f} rows/sec)")
    print(f"end to end:      {args.messages / (produced + waited):,.0f} events/sec")

    # Fault-to-alert: two high-CPU messages, as the worker needs two in a row.
    before = await conn.fetchval(
        "SELECT count(*) FROM incidents WHERE entity_id = $1", fault_device
    )
    sent = time.perf_counter()
    for _ in range(2):
        await producer.send(TOPIC, message(fault_device, 99.0, stamp), key=b"e2e")
    await producer.flush()

    latency = None
    while time.perf_counter() - sent < args.timeout:
        count = await conn.fetchval(
            "SELECT count(*) FROM incidents WHERE entity_id = $1", fault_device
        )
        if count > before:
            latency = time.perf_counter() - sent
            break
        await asyncio.sleep(0.1)

    if latency is None:
        print("fault to alert:  no incident within the timeout")
    else:
        print(f"fault to alert:  {latency * 1000:.0f} ms")

    await producer.stop()
    if not args.keep:
        await conn.execute("DELETE FROM telemetry_samples WHERE device_id LIKE $1", "e2e-%")
        await conn.execute("DELETE FROM incidents WHERE entity_id LIKE $1", "e2e-%")
        print("cleanup:        test rows removed")
    await conn.close()
    return 0 if latency is not None else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
