"""
Train, validate and test the Cisco IE detector, then report overall performance.

Steps for each fault capture:
1. Build features: signals, log1p copies, deltas, link-state ratio (netmind.ml.cisco).
2. Split each device by time: normal buckets 60% train, 20% validation, 20% test.
   Fault events: earliest half to validation, later half to test, none in train.
3. Fit the Isolation Forest and the robust z baseline on train.
4. Choose the fusion and cutoff on validation, ranked by validation PR-AUC under a
   5% false-alarm limit. Test data is not touched during this choice.
5. Score the test part two ways:
   - bucket level: precision, recall, F1, PR-AUC, ROC-AUC, achieved false alarms;
   - event level: alerts merged per device, event precision and recall, false alerts
     per hour, and the delay from event start to the first alert.
6. Pool the test rows of all captures for the overall score.

Usage:
    python scripts/benchmark_cisco.py
    python scripts/benchmark_cisco.py --limit 3000000
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from netmind.ml.cisco import (
    aggregate_buckets,
    build_features,
    device_baseline,
    download,
    load_truth,
    split_by_device,
    zmax,
)
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    average_precision_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

OUT_DIR = Path(__file__).resolve().parents[1] / "models" / "cisco-ie"
CAPTURES = ("bgp", "bgp_app", "bgp_noapp", "portflap")

FUSIONS = ("z", "forest", "either")
FAR_TARGETS = (0.01, 0.02, 0.05, 0.10)
FALSE_ALARM_LIMIT = 0.05
SWEEP_FARS = (0.005, 0.01, 0.02, 0.05, 0.10, 0.20)

ALERT_GAP = 60  # separate hit runs closer than this belong to one alert
MATCH_TOLERANCE = 60  # an alert may start this long before an event
MIN_RUN = 2  # consecutive hit buckets needed before an alert is raised


def dataset_rows(dataset: str, limit: int):
    keys, rows, signals = aggregate_buckets(download(dataset), 10, limit)
    # build_features sorts the keys, so use the same order for the labels.
    ordered = sorted(keys)
    x, names = build_features(ordered, rows, signals)

    devices = np.array([k[0] for k in ordered])
    stamps = np.array([k[1] * 10 for k in ordered], dtype=np.int64)

    windows = load_truth(dataset)
    label = np.zeros(len(ordered), dtype=int)
    for i, (device, stamp) in enumerate(zip(devices, stamps, strict=True)):
        label[i] = int(any(s <= stamp <= e for s, e in windows.get(device, [])))
    return x, names, devices, stamps, label, windows


def per_device_stats(x, devices, train: np.ndarray, far: float) -> dict[str, dict]:
    stats: dict[str, dict] = {}
    for device in np.unique(devices):
        idx = np.flatnonzero((devices == device) & train)
        if idx.size < 20:
            continue
        stats[str(device)] = device_baseline(x[idx], x[idx], far)
    return stats


def z_ratios(x, devices, stats: dict[str, dict]) -> np.ndarray:
    ratio = np.zeros(x.shape[0])
    for i, device in enumerate(devices):
        block = stats.get(str(device))
        if block is not None:
            ratio[i] = zmax(x[i : i + 1], block)[0]
    return ratio


def fusion_score(z_ratios_, forest_scores, fusion, z_cut, f_cut) -> np.ndarray:
    if fusion == "z":
        return z_ratios_ / max(z_cut, 1e-9)
    if fusion == "forest":
        return forest_scores / max(f_cut, 1e-9)
    return np.maximum(z_ratios_ / max(z_cut, 1e-9), forest_scores / max(f_cut, 1e-9))


def pick(z_ratios_, forest_scores, label, val, far) -> dict:
    """
    Pick the fusion and cutoffs on validation only, never on test.

    Validation holds the early fault events, so the choice is ranked by PR-AUC there,
    under a false-alarm limit. PR-AUC suits a rare, short fault better than F1.
    """
    normal_val = val & (label == 0)
    z_cut = float(np.quantile(z_ratios_[normal_val], 1.0 - far))
    f_cut = float(np.quantile(forest_scores[normal_val], 1.0 - far))

    y = label[val]
    if y.sum() == 0:
        # No fault landed in validation. There is nothing to rank, so take the rule that
        # was stable on the captures that do have validation faults.
        return {
            "fusion": "forest",
            "far_target": far,
            "z_cutoff": z_cut,
            "forest_cutoff": f_cut,
            "val_pr_auc": 0.0,
            "val_false_alarm_rate": float((z_ratios_[normal_val] >= z_cut).mean()),
        }

    candidates = []
    for fusion in FUSIONS:
        score = fusion_score(z_ratios_, forest_scores, fusion, z_cut, f_cut)
        pred = (score[val] >= 1.0).astype(int)
        false_alarm = float(pred[y == 0].mean()) if (y == 0).any() else 0.0
        if y.sum() == 0 or not (y == 0).any():
            continue
        candidates.append(
            {
                "fusion": fusion,
                "far_target": far,
                "z_cutoff": z_cut,
                "forest_cutoff": f_cut,
                "val_pr_auc": float(average_precision_score(y, score[val])),
                "val_false_alarm_rate": false_alarm,
            }
        )

    allowed = [c for c in candidates if c["val_false_alarm_rate"] <= FALSE_ALARM_LIMIT]
    if not allowed:
        if candidates:
            return min(candidates, key=lambda c: c["val_false_alarm_rate"])
        return {
            "fusion": "z",
            "far_target": far,
            "z_cutoff": z_cut,
            "forest_cutoff": f_cut,
            "val_pr_auc": 0.0,
            "val_false_alarm_rate": 1.0,
        }

    best = max(allowed, key=lambda c: c["val_pr_auc"])
    # When validation cannot tell the rules apart, prefer the forest. It was the more
    # stable rule on every capture; a z-only model drifts with the traffic level.
    forest = next((c for c in allowed if c["fusion"] == "forest"), None)
    if forest is not None and best["fusion"] != "forest":
        if best["val_pr_auc"] - forest["val_pr_auc"] < 0.02:
            return forest
    return best


def group_alerts(stamps: np.ndarray, hit: np.ndarray) -> list[tuple[int, int]]:
    """
    Merge hit buckets into alerts: (start, end).

    A run must hold MIN_RUN consecutive buckets before it counts, and runs closer than
    ALERT_GAP are merged. One isolated bucket is treated as noise, as the live worker does.
    """
    order = np.argsort(stamps)
    times, flags = stamps[order], hit[order].astype(bool)

    runs: list[list[int]] = []
    current: list[int] = []
    for stamp, flagged in zip(times, flags, strict=True):
        if not flagged:
            continue
        if current and stamp - current[-1] > 10:
            runs.append(current)
            current = []
        current.append(int(stamp))
    if current:
        runs.append(current)

    alerts: list[tuple[int, int]] = []
    for run in runs:
        if len(run) < MIN_RUN:
            continue
        if alerts and run[0] - alerts[-1][1] <= ALERT_GAP:
            alerts[-1] = (alerts[-1][0], run[-1])
        else:
            alerts.append((run[0], run[-1]))
    return alerts


def event_scores(devices, stamps, hit, windows, in_scope, window_start: int) -> dict:
    """
    Event-level view: group hits into alerts, match them to faults.

    Returns event precision, event recall, false alerts per observed hour and the median
    delay from fault start to the first alert. Only faults inside the test time range of
    their device are counted, because faults outside it have no rows to score.
    """
    alerts = 0
    matched_alerts = 0
    events = 0
    hit_events = 0
    observed_seconds = 0.0
    delays: list[int] = []

    for device in np.unique(devices[in_scope]):
        mask = in_scope & (devices == device)
        t = stamps[mask]
        observed_seconds += float(t.max() - t.min()) if t.size > 1 else 0.0
        events_here = [
            (s, e) for s, e in windows.get(str(device), []) if e >= window_start and s <= t.max()
        ]
        events += len(events_here)

        for start, _end in group_alerts(t, hit[mask].astype(bool)):
            alerts += 1
            match = next(
                (
                    (s, e)
                    for s, e in events_here
                    if start >= s - MATCH_TOLERANCE and start <= e + MATCH_TOLERANCE
                ),
                None,
            )
            if match is not None:
                matched_alerts += 1
                delays.append(start - match[0])

        for start, end in events_here:
            window = mask & (stamps >= start - MATCH_TOLERANCE) & (stamps <= end + MATCH_TOLERANCE)
            if hit[window].any():
                hit_events += 1

    hours = observed_seconds / 3600.0
    return {
        "hours": hours,
        "alerts": alerts,
        "matched_alerts": matched_alerts,
        "event_precision": matched_alerts / alerts if alerts else 0.0,
        "events": events,
        "events_hit": hit_events,
        "event_recall": hit_events / events if events else 0.0,
        "false_alerts_per_hour": (alerts - matched_alerts) / hours if hours else 0.0,
        "median_delay_seconds": float(np.median(delays)) if delays else None,
    }


def metrics(label, predictions, score) -> dict:
    normal = label == 0
    result = {
        "rows": int(label.size),
        "positives": int(label.sum()),
        "precision": float(precision_score(label, predictions, zero_division=0)),
        "recall": float(recall_score(label, predictions, zero_division=0)),
        "f1": float(f1_score(label, predictions, zero_division=0)),
        "false_alarm_rate": float(predictions[normal].mean()) if normal.any() else 0.0,
    }
    if 0 < label.sum() < label.size:
        result["pr_auc"] = float(average_precision_score(label, score))
        result["roc_auc"] = float(roc_auc_score(label, score))
    return result


def run_capture(dataset: str, limit: int) -> tuple[dict, dict]:
    x, names, devices, stamps, label, windows = dataset_rows(dataset, limit)
    train, val, test = split_by_device(devices, stamps, label)

    forest = IsolationForest(n_estimators=300, random_state=42, n_jobs=-1)
    forest.fit(x[train])
    forest_scores = -forest.score_samples(x)

    best = None
    for far in FAR_TARGETS:
        stats = per_device_stats(x, devices, train, far)
        z_r = z_ratios(x, devices, stats)
        candidate = pick(z_r, forest_scores, label, val, far)
        if best is None or candidate["val_pr_auc"] > best["val_pr_auc"]:
            best = candidate

    stats = per_device_stats(x, devices, train, best["far_target"])
    z_r = z_ratios(x, devices, stats)
    score = fusion_score(
        z_r, forest_scores, best["fusion"], best["z_cutoff"], best["forest_cutoff"]
    )
    hit = (score >= 1.0).astype(int)

    test_metrics = metrics(label[test], hit[test], score[test])
    events = event_scores(devices, stamps, hit, windows, test, int(stamps[test].min()))

    block = {
        "dataset": dataset,
        "features": len(names),
        "train_rows": int(train.sum()),
        "validation_rows": int(val.sum()),
        "test_rows": int(test.sum()),
        "config": best,
        **test_metrics,
        **events,
    }
    pool = {"label": label[test], "prediction": hit[test], "score": score[test]}
    return block, pool


def print_block(name: str, block: dict) -> None:
    print(f"\n{name}")
    print(
        f"  rows: train {block.get('train_rows')}, val {block.get('validation_rows')}, "
        f"test {block.get('test_rows')}"
    )
    if "precision" in block:
        config = block.get("config", {})
        print(f"  features: {block.get('features')}")
        print(
            f"  chosen:   {config.get('fusion')} fusion, far target {config.get('far_target')}, "
            f"val pr-auc {config.get('val_pr_auc', float('nan')):.3f}"
        )
        print(
            f"  buckets:  precision {block['precision']:.3f}  recall {block['recall']:.3f}  "
            f"f1 {block['f1']:.3f}"
        )
        print(
            f"  ranking:  pr-auc {block.get('pr_auc', float('nan')):.3f}  "
            f"roc-auc {block.get('roc_auc', float('nan')):.3f}"
        )
        print(f"  false alarms: {block['false_alarm_rate']:.2%} of normal buckets")
        if "events" in block:
            print(
                f"  events:   {block['events_hit']}/{block['events']} hit, "
                f"event precision {block['event_precision']:.3f}, "
                f"{block['false_alerts_per_hour']:.1f} false alerts/hour"
            )
            delay = block.get("median_delay_seconds")
            print(f"  delay:    {delay if delay is None else round(delay)} s median to alert")


def sweep_capture(dataset: str, limit: int) -> tuple[list[dict], int]:
    """One row per cutoff: achieved false alarms and event recall on the test part."""
    x, _names, devices, stamps, label, windows = dataset_rows(dataset, limit)
    train, _val, test = split_by_device(devices, stamps, label)

    forest = IsolationForest(n_estimators=300, random_state=42, n_jobs=-1)
    forest.fit(x[train])
    scores = -forest.score_samples(x)

    normals = test & (label == 0)
    start = int(stamps[test].min())
    rows = []
    for far in SWEEP_FARS:
        cut = float(np.quantile(scores[normals], 1.0 - far))
        hit = (scores >= cut).astype(int)
        events = event_scores(devices, stamps, hit, windows, test, start)
        rows.append(
            {
                "far": far,
                "achieved_fa": float(hit[normals].mean()),
                "events_hit": events["events_hit"],
                "events": events["events"],
                "alerts": events["alerts"],
                "matched_alerts": events["matched_alerts"],
                "hours": events["hours"],
            }
        )
    return rows, int(normals.sum())


def print_sweep(results: dict[str, tuple[list[dict], int]]) -> None:
    print("\nFalse-alarm target vs event recall (test part, Isolation Forest)")
    print("  target   achieved FA   events hit   event precision   false alerts/hour")
    for i, far in enumerate(SWEEP_FARS):
        rows = [rows[i] for rows, _count in results.values()]
        counts = [count for _rows, count in results.values()]
        hit = sum(r["events_hit"] for r in rows)
        total = sum(r["events"] for r in rows)
        alerts = sum(r["alerts"] for r in rows)
        matched = sum(r["matched_alerts"] for r in rows)
        hours = sum(r["hours"] for r in rows)
        achieved = sum(r["achieved_fa"] * c for r, c in zip(rows, counts, strict=True)) / sum(
            counts
        )
        precision = matched / alerts if alerts else 0.0
        per_hour = (alerts - matched) / hours if hours else 0.0
        print(
            f"  {far:5.1%}    {achieved:8.2%}   {hit:2d}/{total:2d}"
            f"          {precision:.3f}              {per_hour:.1f}"
        )

    print("\nEvent recall per capture")
    print("  capture     " + "  ".join(f"{far:5.1%}" for far in SWEEP_FARS))
    for name, (rows, _count) in results.items():
        cells = "  ".join(
            f"{r['events_hit']}/{r['events']}" if r["events"] else "  -/- " for r in rows
        )
        print(f"  {name:10s}  {cells}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Train, validate and test on Cisco IE.")
    parser.add_argument("--limit", type=int, default=3_000_000, help="rows per file")
    parser.add_argument(
        "--sweep", action="store_true", help="show the false-alarm vs event-recall trade-off"
    )
    args = parser.parse_args()

    if args.sweep:
        sweep = {}
        for dataset in CAPTURES:
            print(f"Sweeping {dataset} ...")
            sweep[dataset] = sweep_capture(dataset, args.limit)
        print_sweep(sweep)
        return 0

    results = {}
    pools = []
    for dataset in CAPTURES:
        print(f"Running {dataset} ...")
        block, pool = run_capture(dataset, args.limit)
        results[dataset] = block
        pools.append(pool)
        print_block(dataset, block)

    pooled_label = np.concatenate([p["label"] for p in pools])
    pooled_pred = np.concatenate([p["prediction"] for p in pools])
    pooled_score = np.concatenate([p["score"] for p in pools])
    overall = metrics(pooled_label, pooled_pred, pooled_score)
    overall["events"] = sum(r["events"] for r in results.values())
    overall["events_hit"] = sum(r["events_hit"] for r in results.values())
    overall["alerts"] = sum(r["alerts"] for r in results.values())
    overall["matched_alerts"] = sum(r["matched_alerts"] for r in results.values())
    overall["event_precision"] = (
        overall["matched_alerts"] / overall["alerts"] if overall["alerts"] else 0.0
    )
    overall["event_recall"] = (
        overall["events_hit"] / overall["events"] if overall["events"] else 0.0
    )
    overall["hours"] = sum(r["hours"] for r in results.values())
    overall["false_alerts_per_hour"] = (
        (overall["alerts"] - overall["matched_alerts"]) / overall["hours"]
        if overall["hours"]
        else 0.0
    )
    delays = [r["median_delay_seconds"] for r in results.values() if r["median_delay_seconds"]]
    overall["median_delay_seconds"] = float(np.median(delays)) if delays else None

    print_block(
        "overall (pooled test rows of all captures)",
        {
            "train_rows": sum(r["train_rows"] for r in results.values()),
            "validation_rows": sum(r["validation_rows"] for r in results.values()),
            "test_rows": overall["rows"],
            "features": results[CAPTURES[0]]["features"],
            **overall,
        },
    )

    results["overall"] = overall
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "benchmark.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_DIR / 'benchmark.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
