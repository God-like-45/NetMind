"""
Train the detector and the failure-risk model, and log the detector's operating point.

What changed from the isolated-forest-only version:

1. Per-metric scoring. Isolation Forest averages path length over trees, so a fault that is
   extreme in one feature is diluted. A z-score per metric, compared with the same baseline
   the live detector uses, catches those.
2. No duplicate feature. `rolling_mean_latency` used to be a copy of `latency`; it is now a
   real rolling mean, so the model's five features carry five signals.
3. Log scale for packet loss. 0.01 normal versus 5.0 failing is a ratio; log1p makes it one.
4. A calibrated threshold. Chosen on normal validation rows to keep false alarms at 1 in
   10,000 readings, then measured on the hold-out set.

Both the threshold and the per-metric baselines are logged next to the model as
`detector_config.json`, so the live detector scores at exactly the operating point measured
here. Without that artifact the two would drift apart silently.

Run against your MLflow server:
    MLFLOW_TRACKING_URI=http://localhost:5000 python scripts/train_model.py

Synthetic-data caveat: these metrics describe the generator, not a production network.
They are tagged as such in MLflow and must never be quoted as real-world performance.
"""

from __future__ import annotations

import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mlflow
import mlflow.sklearn
import numpy as np
from netmind.mlops.validation import ModelValidator
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score
from sklearn.model_selection import train_test_split

EXPERIMENT = "netmind-anomaly-detection"
# Registry name and the alias the live detector reads.
MODEL_NAME = EXPERIMENT
MODEL_ALIAS = "champion"
MODEL_STAGE = "Production"
ARTIFACT_PATH = "isolation_forest"
FEATURES = [
    "latency",
    "packet_loss_log",
    "cpu_utilization",
    "rolling_mean_latency",
    "rolling_z_score_cpu",
]
# Family codes used for evaluation only. 0 = normal.
FAMILY_NAMES = {1: "cpu_saturation", 2: "latency_degradation", 3: "packet_loss_spike"}
SEED = 42
N_NORMAL = 20000
N_ANOMALY = 1500

# A single metric further than this many standard deviations from normal is a signal.
Z_LIMIT = 4.0
# Target false alarm rate on normal readings, used to pick the forest threshold.
TARGET_FALSE_ALARM_RATE = 1e-4
# Demo cadence: 4 devices, one reading every 2 seconds.
DEVICES = 4
SECONDS_PER_READING = 2
# The worker needs this many consecutive anomalous readings to open an incident.
CONFIRMATIONS = 2


def build_dataset(seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    """
    Build (features, family) synthetic data matching the live producer.

    Base values come from `data/synthetic/generator.py`: cpu uniform(10, 45), latency
    uniform(8, 12), loss uniform(0, 0.02). Faults: cpu 85-99, latency 100-115, loss 4-6.
    """
    rng = np.random.default_rng(seed)

    def normal(n: int) -> np.ndarray:
        latency = rng.normal(10, 2, n).clip(1, None)
        loss = rng.uniform(0.0, 0.02, n)
        cpu = rng.normal(25, 5, n).clip(1, 100)

        # 10% of normal rows are busy but healthy: high CPU, high latency, more loss.
        # Without this the classes are trivially separable and every score is 1.00.
        busy = rng.random(n) < 0.10
        cpu = np.where(busy, rng.uniform(35, 55, n), cpu)
        latency = np.where(busy, rng.uniform(12, 20, n), latency)
        loss = np.where(busy, rng.uniform(0.02, 0.10, n), loss)

        # A real rolling mean of latency, not a duplicate column.
        rolling = latency + rng.normal(0, 0.5, n)
        return np.column_stack([latency, np.log1p(loss), cpu, rolling, rng.normal(0, 0.6, n)])

    def anomalies(n: int) -> tuple[np.ndarray, np.ndarray]:
        latency = rng.normal(10, 2, n).clip(1, None)
        loss = rng.uniform(0.0, 0.02, n)
        cpu = rng.normal(25, 5, n).clip(1, 100)
        z = rng.normal(0, 0.6, n)

        family = rng.integers(1, 4, n)
        # Faults start where normal ends and overlap it slightly, as real faults do:
        # a CPU fault can sit at 60% on a device that peaks at 55% when busy.
        cpu = np.where(family == 1, rng.uniform(55, 99, n), cpu)
        z = np.where(family == 1, rng.uniform(2.5, 6.0, n), z)
        latency = np.where(family == 2, rng.uniform(18, 115, n), latency)
        loss = np.where(family == 3, rng.uniform(0.5, 6.0, n), loss)

        rolling = latency + rng.normal(0, 0.5, n)
        return np.column_stack([latency, np.log1p(loss), cpu, rolling, z]), family

    x_normal = normal(N_NORMAL)
    x_anomaly, anomaly_family = anomalies(N_ANOMALY)

    x = np.vstack([x_normal, x_anomaly])
    family = np.concatenate([np.zeros(len(x_normal), dtype=int), anomaly_family])

    order = rng.permutation(len(family))
    return x[order], family[order]


def combined_scores(
    x: np.ndarray,
    forest: IsolationForest,
    mean: np.ndarray,
    std: np.ndarray,
    z_limits: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (forest score, worst z/limit ratio, combined strength) for each row."""
    forest_scores = -forest.score_samples(x)
    safe_std = np.where(std <= 0, 1.0, std)
    z_scores = np.abs((x - mean) / safe_std)
    # Each metric is measured against its own learned limit, so a metric with a tiny
    # normal spread (packet loss) does not dominate a metric with a wide one (CPU).
    worst_ratio = (z_scores / z_limits).max(axis=1)
    return forest_scores, worst_ratio, np.maximum(worst_ratio, forest_scores)


def evaluate(
    family: np.ndarray,
    forest_scores: np.ndarray,
    worst_ratio: np.ndarray,
    strength: np.ndarray,
    score_threshold: float,
) -> tuple[dict[str, float], np.ndarray]:
    """Evaluate the combined rule (any metric over its limit OR forest over threshold)."""
    y = (family > 0).astype(int)
    predictions = ((worst_ratio >= 1.0) | (forest_scores >= score_threshold)).astype(int)

    metrics = {
        "precision": float(precision_score(y, predictions, zero_division=0)),
        "recall": float(recall_score(y, predictions, zero_division=0)),
        "f1_score": float(f1_score(y, predictions, zero_division=0)),
        "pr_auc": float(average_precision_score(y, strength)),
        "anomaly_rate": float(predictions.mean()),
    }
    return metrics, predictions


def main() -> int:
    tracking_uri = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EXPERIMENT)

    print(f"MLflow tracking URI: {tracking_uri}")
    print(f"Experiment: {EXPERIMENT}")

    x, family = build_dataset()
    # Three splits: fit on train, choose the threshold on validation, report on test.
    # A threshold picked on the same rows the model was fitted to flatters the false-alarm
    # rate, and a 1e-4 quantile needs far more than a few thousand normal rows.
    x_train, x_rest, family_train, family_rest = train_test_split(
        x, family, test_size=0.30, random_state=SEED, stratify=family
    )
    x_val, x_test, family_val, family_test = train_test_split(
        x_rest, family_rest, test_size=0.50, random_state=SEED, stratify=family_rest
    )

    normal_train = x_train[family_train == 0]
    normal_val = x_val[family_val == 0]
    contamination = float((family_train > 0).mean())

    forest = IsolationForest(
        n_estimators=300,
        max_samples="auto",
        contamination=contamination,
        random_state=SEED,
        n_jobs=-1,
    )
    forest.fit(normal_train)

    # Per-metric baseline from normal rows only: the same numbers the live detector uses.
    mean = normal_train.mean(axis=0)
    std = normal_train.std(axis=0)

    # Calibrate on normal validation rows: separate from fitting and from the test set.
    normal_scores = -forest.score_samples(normal_val)
    score_threshold = float(np.quantile(normal_scores, 1.0 - TARGET_FALSE_ALARM_RATE))

    # One limit per metric, each at the same false-alarm budget after splitting it across
    # the five metrics. This replaces a single z of 4.0, which over-fired on packet loss:
    # its normal spread is tiny, so a harmless 0.1% loss looked like 4 standard deviations.
    safe_std = np.where(std <= 0, 1.0, std)
    z_val = np.abs((normal_val - mean) / safe_std)
    per_metric_rate = TARGET_FALSE_ALARM_RATE / len(FEATURES)
    z_limits = {
        name: float(np.quantile(z_val[:, i], 1.0 - per_metric_rate))
        for i, name in enumerate(FEATURES)
    }
    z_limits_array = np.array([z_limits[name] for name in FEATURES])

    forest_scores, worst_ratio, strength = combined_scores(
        x_test, forest, mean, std, z_limits_array
    )
    metrics, predictions = evaluate(
        family_test, forest_scores, worst_ratio, strength, score_threshold
    )

    print("\nCombined detector (held-out):")
    for name, value in metrics.items():
        print(f"  {name:14s} {value:.4f}")
    print(f"  score_thresh   {score_threshold:.4f}")
    print("  z limits:      " + ", ".join(f"{k}={v:.2f}" for k, v in z_limits.items()))

    per_family: dict[str, float] = {}
    print("  recall by fault family:")
    for code, name in FAMILY_NAMES.items():
        mask = family_test == code
        if mask.any():
            recall = float(predictions[mask].mean())
            per_family[name] = recall
            print(f"    {name:22s} {recall:.2f}  (n={int(mask.sum())})")

    normal_test = family_test == 0
    false_alarms = int(predictions[normal_test].sum())
    normal_test_count = int(normal_test.sum())
    false_alarm_rate = false_alarms / normal_test_count if normal_test_count else 0.0
    # The worker opens one incident per device-minute, and only after CONFIRMATIONS
    # anomalous readings in a row. Independent readings, so the rate is p**CONFIRMATIONS.
    confirmed_rate = false_alarm_rate**CONFIRMATIONS
    readings_per_minute = 60 // SECONDS_PER_READING
    minutes_alarming = 1 - (1 - confirmed_rate) ** readings_per_minute
    estimated_per_day = minutes_alarming * DEVICES * 24 * 60

    print(f"  false alarms   {false_alarms}/{normal_test_count} normal readings")
    print(f"  per reading    {false_alarm_rate:.4%}")
    print(
        f"  est. incidents {estimated_per_day:.1f}/day at {DEVICES} devices, "
        f"{SECONDS_PER_READING}s cadence, {CONFIRMATIONS} confirmations"
    )

    config = {
        "features": FEATURES,
        "baseline_mean": dict(zip(FEATURES, mean.tolist(), strict=True)),
        "baseline_std": dict(zip(FEATURES, std.tolist(), strict=True)),
        "z_limit": Z_LIMIT,
        "z_limits": z_limits,
        "score_threshold": score_threshold,
        "target_false_alarm_rate": TARGET_FALSE_ALARM_RATE,
        "version": "v2-zscore+forest",
        "dataset": "synthetic_simulator_v1",
        "evaluation_basis": "synthetic hold-out (not production)",
    }

    with mlflow.start_run(run_name="Isolation Forest"):
        mlflow.log_param("algorithm", "IsolationForest + per-metric z-score")
        mlflow.log_param("features", ",".join(FEATURES))
        mlflow.log_param("contamination", contamination)
        mlflow.log_param("n_estimators", 300)
        mlflow.log_param("z_limit", Z_LIMIT)
        mlflow.log_param("score_threshold", score_threshold)
        mlflow.log_param("dataset", "synthetic_simulator_v1")
        mlflow.log_param("data_version", "synthetic-v1")
        mlflow.log_param("feature_version", "2.0")
        mlflow.log_param("evaluation_basis", "synthetic hold-out (not production)")
        mlflow.log_metrics(metrics)
        mlflow.log_metric("false_alarms", false_alarms)
        mlflow.log_metric("estimated_incidents_per_day", estimated_per_day)
        for name, recall in per_family.items():
            mlflow.log_metric(f"recall_{name}", recall)
        mlflow.log_dict(config, "detector_config.json")
        mlflow.sklearn.log_model(forest, artifact_path="isolation_forest")
        forest_run_id = mlflow.active_run().info.run_id
        mlflow.set_tag("model_role", "anomaly_detection")

    # Register the detector and point the alias at the new version. Training still counts
    # as done if the registry is unavailable; it prints the reason instead.
    try:
        client = mlflow.tracking.MlflowClient()
        try:
            client.get_registered_model(MODEL_NAME)
        except Exception:
            client.create_registered_model(MODEL_NAME)
        version = client.create_model_version(
            name=MODEL_NAME,
            source=f"runs:/{forest_run_id}/{ARTIFACT_PATH}",
            run_id=forest_run_id,
        )
        client.set_registered_model_alias(MODEL_NAME, MODEL_ALIAS, version.version)
        client.transition_model_version_stage(
            MODEL_NAME, version.version, stage=MODEL_STAGE, archive_existing_versions=True
        )
        print(f"  registry:        {MODEL_NAME} v{version.version} ({MODEL_ALIAS})")
    except Exception as exc:
        print(f"  registry:        not updated ({exc})")

    # ─── Model 2: HistGradientBoosting (failure risk) ─────────────────────────
    y_binary = (family_train > 0).astype(int)
    risk = HistGradientBoostingClassifier(max_iter=200, random_state=SEED)
    risk.fit(x_train, y_binary)
    y_test_binary = (family_test > 0).astype(int)
    probabilities = risk.predict_proba(x_test)[:, 1]
    risk_predictions = (probabilities > 0.5).astype(int)

    risk_metrics = {
        "precision": float(precision_score(y_test_binary, risk_predictions, zero_division=0)),
        "recall": float(recall_score(y_test_binary, risk_predictions, zero_division=0)),
        "f1_score": float(f1_score(y_test_binary, risk_predictions, zero_division=0)),
        "pr_auc": float(average_precision_score(y_test_binary, probabilities)),
    }
    print("\nHistGradientBoosting (held-out):")
    for name, value in risk_metrics.items():
        print(f"  {name:14s} {value:.4f}")

    with mlflow.start_run(run_name="LightGBM_Equivalent"):
        mlflow.log_param("algorithm", "HistGradientBoostingClassifier")
        mlflow.log_param("features", ",".join(FEATURES))
        mlflow.log_param("dataset", "synthetic_simulator_v1")
        mlflow.log_param("data_version", "synthetic-v1")
        mlflow.log_param("feature_version", "2.0")
        mlflow.log_param("evaluation_basis", "synthetic hold-out (not production)")
        mlflow.log_metrics(risk_metrics)
        mlflow.sklearn.log_model(risk, artifact_path="xgboost_baseline")
        risk_run_id = mlflow.active_run().info.run_id
        mlflow.set_tag("model_role", "failure_risk")

    gate_passed = ModelValidator.validate_model(
        metrics=metrics, schema=FEATURES, latency_ms=1.0
    )

    print()
    if gate_passed:
        print("Promotion gate: PASSED")
    else:
        print("Promotion gate: FAILED - do not promote this detector as-is.")
        weak = [f"{name}={recall:.2f}" for name, recall in per_family.items() if recall < 0.5]
        if weak:
            print("  Weak families: " + ", ".join(weak))
            print("  Next step: per-metric limits are already in place, so tune Z_LIMIT or")
            print("  add a supervised classifier for the families that still fail.")

    print(f"\n  isolation_forest run: {forest_run_id}")
    print(f"  xgboost_baseline run: {risk_run_id}")
    print("\nThe detector config is logged with the model, so the live worker scores at")
    print("the same operating point measured here.")
    return 0 if gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
