"""
Measure the scaling numbers the architecture doc lists as targets.

What is measured here, on this laptop, with the local stack:

1. Telemetry parse rate: rows turned into readings per second, from a cached Cisco file.
2. Model scoring rate: Isolation Forest rows scored per second on 31 features.
3. API latency: p50 and p99 of GET /health on a local uvicorn process.
4. RAG search latency: p50 and p99 of a vector search in Qdrant, embedding time excluded.

What is not measured: end-to-end Kafka ingestion at 50,000 events/sec, the agent run
time (LangGraph is not installed here), and anything across replicas. Those stay labelled
as targets.

Usage:
    python scripts/bench_scaling.py
    python scripts/bench_scaling.py --requests 300
"""

from __future__ import annotations

import argparse
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
import numpy as np
from netmind.ml.cisco import download
from sklearn.ensemble import IsolationForest

ROOT = Path(__file__).resolve().parents[1]
API_PORT = 8010
QDRANT = "http://127.0.0.1:6334"
COLLECTION = "netmind_knowledge"


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * share))
    return ordered[index]


def bench_parse(rows: int) -> dict:
    from netmind.ml.cisco import readings

    path = download("bgp")
    started = time.perf_counter()
    count = 0
    for _ in readings(path):
        count += 1
        if count >= rows:
            break
    elapsed = time.perf_counter() - started
    return {"readings": count, "seconds": elapsed, "per_second": count / elapsed}


def bench_score(rows: int = 20_000) -> dict:
    rng = np.random.default_rng(0)
    x = rng.normal(size=(rows, 31))
    forest = IsolationForest(n_estimators=300, random_state=42, n_jobs=-1).fit(x[:5000])

    started = time.perf_counter()
    for start in range(0, rows, 1000):
        forest.score_samples(x[start : start + 1000])
    elapsed = time.perf_counter() - started
    return {"rows": rows, "seconds": elapsed, "per_second": rows / elapsed}


def bench_api(requests: int) -> dict:
    env = dict(os.environ)
    env.setdefault("POSTGRES_HOST", "localhost")
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "uvicorn", "netmind.main:app", "--port", str(API_PORT)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{API_PORT}/health"
    try:
        for _ in range(120):
            if process.poll() is not None:
                return {"error": "uvicorn exited", "started": False}
            try:
                if httpx.get(url, timeout=1.0).status_code < 500:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            return {"error": "health never answered", "started": False}

        samples: list[float] = []
        with httpx.Client(timeout=5.0) as client:
            for _ in range(requests):
                started = time.perf_counter()
                client.get(url)
                samples.append((time.perf_counter() - started) * 1000)
        return {
            "requests": len(samples),
            "p50_ms": statistics.median(samples),
            "p99_ms": percentile(samples, 0.99),
            "started": True,
        }
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def bench_rag(requests: int) -> dict:
    rng = np.random.default_rng(0)
    vector = rng.normal(size=384).tolist()
    body = {"vector": vector, "limit": 5, "with_payload": False}
    url = f"{QDRANT}/collections/{COLLECTION}/points/search"

    try:
        info = httpx.get(f"{QDRANT}/collections/{COLLECTION}", timeout=3.0).json()
        points = info["result"]["points_count"]
    except (httpx.HTTPError, KeyError):
        return {"error": "qdrant not reachable", "started": False}

    samples: list[float] = []
    with httpx.Client(timeout=5.0) as client:
        for _ in range(requests):
            started = time.perf_counter()
            client.post(url, json=body)
            samples.append((time.perf_counter() - started) * 1000)
    return {
        "points": points,
        "requests": len(samples),
        "p50_ms": statistics.median(samples),
        "p99_ms": percentile(samples, 0.99),
        "started": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure scaling numbers on this machine.")
    parser.add_argument("--requests", type=int, default=200, help="API and RAG requests")
    parser.add_argument("--parse-rows", type=int, default=200_000, help="rows to parse")
    args = parser.parse_args()

    print("Parsing telemetry ...")
    parse = bench_parse(args.parse_rows)
    print(f"  {parse['per_second']:,.0f} readings/sec ({parse['readings']:,} rows)")

    print("Scoring rows ...")
    score = bench_score()
    print(f"  {score['per_second']:,.0f} rows/sec")

    print("Starting API ...")
    api = bench_api(args.requests)
    if api.get("started"):
        print(f"  p50 {api['p50_ms']:.1f} ms, p99 {api['p99_ms']:.1f} ms")
    else:
        print(f"  not measured: {api.get('error')}")

    print("Querying Qdrant ...")
    rag = bench_rag(args.requests)
    if rag.get("started"):
        print(f"  p50 {rag['p50_ms']:.1f} ms, p99 {rag['p99_ms']:.1f} ms")
    else:
        print(f"  not measured: {rag.get('error')}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
