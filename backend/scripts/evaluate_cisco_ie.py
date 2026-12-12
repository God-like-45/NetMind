"""
Measure a Cisco IE detector on the labelled fault files.

Two tests, both on the same labelled data:

1. transfer - load the model trained on the baseline hour and score the capture.
   The forest cutoff can stay as trained, or be re-picked on the capture's scores
   (unsupervised, no labels). This shows how well a model moves to a new session.

2. capture  - fit and calibrate on the earliest normal part of the same capture,
   then test on the rest. Labels are used only to keep event buckets out of the fit.
   This is the usual normal-only training setup and the better result.

Labels come from the dataset itself:
    bgp       2/bgpclear.csv.zip + bgpclear_ground_truth.txt     node, start and end
    portflap  4/portflaptypes.csv.gz + portflap_casedata.txt     event device and times

Reported per file: precision, recall and F1 on 10-second buckets, the achieved
false-alarm rate on normal buckets, and event recall (events with at least one hit
inside the window). The false-alarm budget only sets the cutoffs during calibration;
the printed rate is what the detector achieved on the held-out part. Drift inside a
capture can make the achieved rate higher than the budget.

Usage:
    python scripts/train_cisco_model.py
    python scripts/evaluate_cisco_ie.py
    python scripts/evaluate_cisco_ie.py --dataset bgp --limit 2000000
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
from netmind.ml.cisco import (
    aggregate_buckets,
    device_baseline,
    download,
    load_truth,
    zmax,
)
from sklearn.ensemble import IsolationForest
from sklearn.metrics import f1_score, precision_score, recall_score

DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "cisco-ie"


def z_decisions(x: np.ndarray, devices: np.ndarray, config: dict) -> tuple[np.ndarray, np.ndarray]:
    """Return (z-score, cutoff) per row, using the device's own baseline."""
    ratios = np.zeros(x.shape[0])
    cutoffs = np.zeros(x.shape[0])
    for i, device in enumerate(devices):
        stats = config["devices"].get(str(device), config["global"])
        ratios[i] = zmax(x[i : i + 1], stats)[0]
        cutoffs[i] = stats["z_threshold"]
    return ratios, cutoffs


def scores_of(x: np.ndarray, forest) -> np.ndarray:
    """Anomaly score for each row. Bigger means more unusual."""
    return -forest.score_samples(np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0))


def event_recall(devices, stamps, windows, hit: np.ndarray) -> tuple[int, int]:
    total = sum(len(w) for w in windows.values())
    hit_events = 0
    for device, spans in windows.items():
        for start, end in spans:
            mask = (devices == device) & (stamps >= start) & (stamps <= end)
            if hit[mask].any():
                hit_events += 1
    return hit_events, total


def summarise(label: np.ndarray, predictions: np.ndarray) -> dict:
    normal = label == 0
    return {
        "precision": float(precision_score(label, predictions, zero_division=0)),
        "recall": float(recall_score(label, predictions, zero_division=0)),
        "f1": float(f1_score(label, predictions, zero_division=0)),
        "false_alarm_rate": float(predictions[normal].mean()) if normal.any() else 0.0,
    }


def fit_on_capture(
    x: np.ndarray, devices: np.ndarray, label: np.ndarray, stamps: np.ndarray, far: float
) -> tuple[np.ndarray, np.ndarray]:
    """
    Fit per device on the earliest normal buckets of this capture, test on the rest.

    Normal buckets are split 60/20/20 into fit, calibration and test. Event buckets
    always land in the test part. Returns the test mask and predictions for all rows.
    """
    test_parts: list[np.ndarray] = []
    fit_parts: list[np.ndarray] = []
    cal_parts: list[np.ndarray] = []

    for device in np.unique(devices):
        idx = np.flatnonzero((devices == device) & (label == 0))
        idx = idx[np.argsort(stamps[idx])]
        if idx.size < 50:
            continue
        n_fit = int(idx.size * 0.6)
        n_cal = int(idx.size * 0.2)
        fit_parts.append(idx[:n_fit])
        cal_parts.append(idx[n_fit : n_fit + n_cal])
        test_parts.append(idx[n_fit + n_cal :])

    fit = np.concatenate(fit_parts) if fit_parts else np.array([], dtype=int)
    cal = np.concatenate(cal_parts) if cal_parts else np.array([], dtype=int)
    test_normal = np.concatenate(test_parts) if test_parts else np.array([], dtype=int)
    if fit.size == 0 or cal.size == 0:
        return np.zeros(x.shape[0], dtype=bool), np.zeros(x.shape[0], dtype=int)

    forest = IsolationForest(n_estimators=300, random_state=42, n_jobs=-1)
    forest.fit(x[fit])

    stats: dict[str, dict] = {}
    for device in np.unique(devices):
        fit_dev = fit[devices[fit] == device]
        cal_dev = cal[devices[cal] == device]
        if fit_dev.size < 30 or cal_dev.size < 10:
            continue
        block = x[np.concatenate([fit_dev, cal_dev])]
        stats[str(device)] = device_baseline(block, x[cal_dev], far)

    config: dict = {"devices": stats, "global": stats[next(iter(stats))] if stats else {}}
    ratios, cutoffs = z_decisions(x, devices, config)
    scores = scores_of(x, forest)
    forest_cutoff = float(np.quantile(scores[cal], 1.0 - far))

    test_idx = np.concatenate([test_normal, np.flatnonzero(label == 1)])
    hit = (ratios[test_idx] >= cutoffs[test_idx]) | (scores[test_idx] >= forest_cutoff)

    predictions = np.zeros(x.shape[0], dtype=int)
    predictions[test_idx] = hit.astype(int)
    test_mask = np.zeros(x.shape[0], dtype=bool)
    test_mask[test_idx] = True
    return test_mask, predictions


def evaluate(dataset: str, model_dir: Path, limit: int) -> dict:
    bundle = joblib.load(model_dir / "model.joblib")
    forest = bundle["forest"]
    config = bundle["config"]

    path = download(dataset)
    keys, rows, _signals = aggregate_buckets(path, config["bucket_seconds"], limit)
    if not keys:
        return {"dataset": dataset, "error": "no buckets"}

    x = np.array(
        [[rows[k].get(n, 0.0) for n in config["feature_names"]] for k in keys], dtype=float
    )
    devices = np.array([k[0] for k in keys])
    stamps = np.array([k[1] * config["bucket_seconds"] for k in keys], dtype=np.int64)

    windows = load_truth(dataset)
    label = np.zeros(len(keys), dtype=int)
    for i, (device, stamp) in enumerate(zip(devices, stamps, strict=True)):
        label[i] = int(any(s <= stamp <= e for s, e in windows.get(device, [])))

    far = config["target_false_alarm_rate"]
    ratios, cutoffs = z_decisions(x, devices, config)
    scores = scores_of(x, forest)

    # Test 1: the baseline-trained model, with two forest cutoff choices.
    static_forest = scores >= config["score_threshold"]
    adaptive_forest = scores >= float(np.quantile(scores, 1.0 - far))
    static = (ratios >= cutoffs) | static_forest
    combined = (ratios >= cutoffs) | adaptive_forest

    transfer = summarise(label, combined.astype(int))
    transfer["event_recall"] = event_recall(devices, stamps, windows, combined)
    transfer["static_threshold"] = summarise(label, static.astype(int))
    transfer["zscore_only"] = summarise(label, (ratios >= cutoffs).astype(int))

    # Test 2: fit on this capture's own early normal buckets.
    mask, capture_predictions = fit_on_capture(x, devices, label, stamps, far)
    capture = summarise(label[mask], capture_predictions[mask])
    capture["event_recall"] = event_recall(
        devices[mask], stamps[mask], windows, capture_predictions[mask].astype(bool)
    )

    return {
        "dataset": dataset,
        "buckets": len(keys),
        "anomalous_buckets": int(label.sum()),
        "events": sum(len(w) for w in windows.values()),
        "transfer": transfer,
        "capture": capture,
    }


def pct(pair: tuple[int, int]) -> str:
    return f"{pair[0]}/{pair[1]}"


def print_result(result: dict) -> None:
    if "error" in result:
        print(f"{result['dataset']}: {result['error']}")
        return

    print(f"\n{result['dataset']}: {result['buckets']} buckets, {result['events']} events")
    for name in ("transfer", "capture"):
        block = result[name]
        print(f"  [{name}]")
        print(f"    precision      {block['precision']:.3f}")
        print(f"    recall         {block['recall']:.3f}")
        print(f"    f1             {block['f1']:.3f}")
        print(f"    false alarms   {block['false_alarm_rate']:.2%} of normal buckets (achieved)")
        print(f"    event recall   {pct(block['event_recall'])} events hit")

    z_only = result["transfer"]["zscore_only"]
    static = result["transfer"]["static_threshold"]
    print(
        f"  [transfer, z only]      precision {z_only['precision']:.3f}, "
        f"recall {z_only['recall']:.3f}, false alarms {z_only['false_alarm_rate']:.2%} achieved"
    )
    print(
        f"  [transfer, static cutoff] precision {static['precision']:.3f}, "
        f"recall {static['recall']:.3f}, "
        f"false alarms {static['false_alarm_rate']:.2%} achieved"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the Cisco detector.")
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--dataset", choices=["bgp", "portflap"], help="one file only")
    parser.add_argument("--limit", type=int, default=2_000_000, help="rows per file")
    args = parser.parse_args()

    if not (args.model_dir / "model.joblib").exists():
        print(f"No model in {args.model_dir}. Run scripts/train_cisco_model.py first.")
        return 1

    datasets = [args.dataset] if args.dataset else ["bgp", "portflap"]
    results = [evaluate(name, args.model_dir, args.limit) for name in datasets]

    for result in results:
        print_result(result)

    out = args.model_dir / "eval_results.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
