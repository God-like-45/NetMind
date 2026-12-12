"""
Train a detector on the Cisco IE baseline capture and save it.

The baseline file has one hour of normal traffic from every switch, with no injected
fault. That makes it a clean fit set: the model never sees a labelled fault.

Method, the same shape as the production detector:
- One row per device per 10-second bucket.
- Isolation Forest on the first part of each device's history.
- Per-device z limits on the rest of that history, at a fixed false-alarm budget.
- A bucket is anomalous when either test fires.

Output:
    backend/models/cisco-ie/model.joblib
    backend/models/cisco-ie/detector_config.json

Usage:
    python scripts/train_cisco_model.py
    python scripts/train_cisco_model.py --target-far 0.02 --out models/cisco-ie
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import joblib
import numpy as np
from netmind.ml.cisco import aggregate_buckets, device_baseline, download, feature_names
from sklearn.ensemble import IsolationForest

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "models" / "cisco-ie"


def main() -> int:
    parser = argparse.ArgumentParser(description="Train a detector on the Cisco baseline.")
    parser.add_argument("--bucket-seconds", type=int, default=10)
    parser.add_argument("--target-far", type=float, default=0.01)
    parser.add_argument("--fit-share", type=float, default=0.7)
    parser.add_argument("--min-device-buckets", type=int, default=50)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    path = download("baseline")
    keys, rows, signals = aggregate_buckets(path, args.bucket_seconds)
    features = feature_names(signals)
    if not keys:
        print("No buckets in the baseline file.")
        return 1

    x = np.array([[rows[k][n] for n in features] for k in keys], dtype=float)
    devices = np.array([k[0] for k in keys])
    buckets = np.array([k[1] for k in keys])

    fit_idx: list[int] = []
    cal_idx: list[int] = []
    device_stats: dict[str, dict[str, list[float]]] = {}

    for device in np.unique(devices):
        idx = np.flatnonzero(devices == device)
        idx = idx[np.argsort(buckets[idx])]
        if idx.size < args.min_device_buckets:
            print(f"Skip {device}: only {idx.size} buckets")
            continue

        n_fit = int(idx.size * args.fit_share)
        fit = idx[:n_fit]
        cal = idx[n_fit:]
        fit_idx.extend(fit.tolist())
        cal_idx.extend(cal.tolist())

        block = x[np.concatenate([fit, cal])]
        device_stats[str(device)] = device_baseline(block, x[cal], args.target_far)

    if not fit_idx or not cal_idx:
        print("Not enough normal history to train and calibrate. Lower --min-device-buckets.")
        return 1

    forest = IsolationForest(n_estimators=300, random_state=args.seed, n_jobs=-1)
    forest.fit(x[fit_idx])

    global_stats = device_baseline(x[fit_idx], x[cal_idx], args.target_far)

    cal_scores = -forest.score_samples(x[cal_idx])
    score_threshold = float(np.quantile(cal_scores, 1.0 - args.target_far))

    config = {
        "dataset": "cisco-ie",
        "source_file": "0/baseline_no_anomaly.csv.gz",
        "bucket_seconds": args.bucket_seconds,
        "feature_names": features,
        "target_false_alarm_rate": args.target_far,
        "score_threshold": score_threshold,
        "global": global_stats,
        "devices": device_stats,
        "fit_buckets": len(fit_idx),
        "calibration_buckets": len(cal_idx),
    }

    args.out.mkdir(parents=True, exist_ok=True)
    joblib.dump({"forest": forest, "config": config}, args.out / "model.joblib")
    (args.out / "detector_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    print(f"Devices trained:  {len(device_stats)}")
    print(f"Fit buckets:      {len(fit_idx)}")
    print(f"Calibration:      {len(cal_idx)}")
    print(f"Score threshold:  {score_threshold:.4f}")
    print(f"Saved to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
