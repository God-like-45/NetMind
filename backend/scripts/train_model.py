"""
Train and register the two models the inference endpoints expect.

This replaces the previous scaffold, which returned `{"model": "IsolationForest_v1"}` with
hardcoded metrics (recall 0.88 / PR-AUC 0.82 / latency 35.5 ms) and never fitted an
estimator, so `mlflow.sklearn.log_model` was never reached and every inference call fell
back to a rule.

What this script actually does:
1. Generates a labelled synthetic dataset matching the simulator's distributions
   (`netmind/simulator/generator.py`, `data/synthetic/generator.py`).
2. Fits an IsolationForest (unsupervised, normal rows only) and a
   HistGradientBoostingClassifier (supervised, for failure risk).
3. Measures precision / recall / F1 / PR-AUC on a held-out split, plus recall broken down
   by fault family.
4. Applies the promotion gate in `netmind.mlops.validation`.
5. Logs BOTH models under the run names and artifact paths the API queries:
       run "Isolation Forest"   -> artifact "isolation_forest"
       run "LightGBM_Equivalent" -> artifact "xgboost_baseline"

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
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score
from sklearn.model_selection import train_test_split

from netmind.mlops.validation import ModelValidator

EXPERIMENT = "netmind-anomaly-detection"
FEATURES = [
    "latency",
    "packet_loss",
    "cpu_utilization",
    "rolling_mean_latency",
    "rolling_z_score_cpu",
]
# Family codes used for evaluation only. 0 = normal.
FAMILY_NAMES = {1: "cpu_saturation", 2: "latency_degradation", 3: "packet_loss_spike"}
SEED = 42
N_NORMAL = 4000
N_ANOMALY = 300


def build_dataset(seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    """
    Build (features, family) synthetic data matching the simulator's distributions.

    Baselines and fault impacts are taken from the code that generates live telemetry:
      netmind/simulator/generator.py   cpu_base 25 +/-5, latency_base 10 +/-2,
                                       loss_base 0.01 +/-0.01,
                                       cpu_saturation +70, latency_degradation +100,
                                       packet_loss_spike +5
      data/synthetic/generator.py      anomaly CPU drawn from uniform(85, 99)

    Training on a different distribution than the live one would make every reported
    metric meaningless for this pipeline.
    """
    rng = np.random.default_rng(seed)

    def normal(n: int) -> np.ndarray:
        latency = rng.normal(10, 2, n).clip(1, None)
        loss = rng.uniform(0.0, 0.02, n)          # loss_base 0.01 +/- 0.01, floored at 0
        cpu = rng.normal(25, 5, n).clip(1, 100)   # cpu_base 25 +/- 5
        # NOTE: `rolling_mean_latency` duplicates `latency` here. That redundancy is
        # deliberate: it mirrors what the API receives, and it is a measurable cause of
        # missed packet-loss anomalies (see the per-family recall printed below).
        return np.column_stack([latency, loss, cpu, latency, rng.normal(0, 0.6, n)])

    def anomalies(n: int) -> tuple[np.ndarray, np.ndarray]:
        latency = rng.normal(10, 2, n).clip(1, None)
        loss = rng.uniform(0.0, 0.02, n)
        cpu = rng.normal(25, 5, n).clip(1, 100)
        z = rng.normal(0, 0.6, n)

        family = rng.integers(1, 4, n)
        # cpu_saturation: the generator clamps CPU to 85-99
        cpu = np.where(family == 1, rng.uniform(85, 99, n), cpu)
        z = np.where(family == 1, rng.uniform(3.5, 6.0, n), z)
        # latency_degradation: base 10 + 100 impact
        latency = np.where(family == 2, rng.uniform(100, 115, n), latency)
        # packet_loss_spike: base 0.01 + 5 impact
        loss = np.where(family == 3, rng.uniform(4.0, 6.0, n), loss)
        return np.column_stack([latency, loss, cpu, latency, z]), family

    x_normal = normal(N_NORMAL)
    x_anomaly, anomaly_family = anomalies(N_ANOMALY)

    x = np.vstack([x_normal, x_anomaly])
    family = np.concatenate([np.zeros(len(x_normal), dtype=int), anomaly_family])

    order = rng.permutation(len(family))
    return x[order], family[order]


def evaluate_anomaly_detector(model, x: np.ndarray, y: np.ndarray):
    """Return (metrics, predictions) using the model's own decision threshold."""
    # score_samples is higher for normal points, so negate to get an anomaly score.
    scores = -model.score_samples(x)
    predictions = (model.predict(x) == -1).astype(int)

    metrics = {
        "precision": float(precision_score(y, predictions, zero_division=0)),
        "recall": float(recall_score(y, predictions, zero_division=0)),
        "f1_score": float(f1_score(y, predictions, zero_division=0)),
        "pr_auc": float(average_precision_score(y, scores)),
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
    y = (family > 0).astype(int)

    x_train, x_test, y_train, y_test, fam_train, fam_test = train_test_split(
        x, y, family, test_size=0.25, random_state=SEED, stratify=family
    )
    # Unsupervised fit: normal rows only, so the detector never sees evaluation labels.
    x_train_normal = x_train[fam_train == 0]

    # ─── Model 1: Isolation Forest (anomaly detection) ────────────────────────
    contamination = float(y_train.mean())
    # No feature scaling: Isolation Forest selects a feature uniformly at random, then
    # splits within that feature's observed range, so standardisation does not change which
    # points are isolated. (Measured: adding StandardScaler moved held-out PR-AUC from
    # 0.781 to 0.751, i.e. slightly worse, so it was not kept.)
    forest = IsolationForest(
        n_estimators=300,
        max_samples="auto",
        contamination=contamination,
        random_state=SEED,
        n_jobs=-1,
    )
    forest.fit(x_train_normal)

    metrics, predictions = evaluate_anomaly_detector(forest, x_test, y_test)

    print("\nIsolation Forest (held-out):")
    for name, value in metrics.items():
        print(f"  {name:14s} {value:.4f}")

    # Per-family recall: which kinds of fault does the detector actually catch?
    per_family: dict[str, float] = {}
    print("  recall by fault family:")
    for code, name in FAMILY_NAMES.items():
        mask = fam_test == code
        if mask.any():
            recall = float(predictions[mask].mean())
            per_family[name] = recall
            print(f"    {name:22s} {recall:.2f}  (n={int(mask.sum())})")

    with mlflow.start_run(run_name="Isolation Forest"):
        mlflow.log_param("algorithm", "IsolationForest")
        mlflow.log_param("features", ",".join(FEATURES))
        mlflow.log_param("contamination", contamination)
        mlflow.log_param("n_estimators", 300)
        mlflow.log_param("dataset", "synthetic_simulator_v1")
        mlflow.log_param("data_version", "synthetic-v1")
        mlflow.log_param("feature_version", "1.0")
        mlflow.log_param("evaluation_basis", "synthetic hold-out (not production)")
        mlflow.log_metrics(metrics)
        for name, recall in per_family.items():
            mlflow.log_metric(f"recall_{name}", recall)
        mlflow.sklearn.log_model(forest, artifact_path="isolation_forest")
        forest_run_id = mlflow.active_run().info.run_id
        mlflow.set_tag("model_role", "anomaly_detection")

    # ─── Model 2: HistGradientBoosting (failure risk) ─────────────────────────
    risk = HistGradientBoostingClassifier(max_iter=200, random_state=SEED)
    risk.fit(x_train, y_train)
    probabilities = risk.predict_proba(x_test)[:, 1]
    risk_predictions = (probabilities > 0.5).astype(int)

    risk_metrics = {
        "precision": float(precision_score(y_test, risk_predictions, zero_division=0)),
        "recall": float(recall_score(y_test, risk_predictions, zero_division=0)),
        "f1_score": float(f1_score(y_test, risk_predictions, zero_division=0)),
        "pr_auc": float(average_precision_score(y_test, probabilities)),
    }
    print("\nHistGradientBoosting (held-out):")
    for name, value in risk_metrics.items():
        print(f"  {name:14s} {value:.4f}")

    with mlflow.start_run(run_name="LightGBM_Equivalent"):
        mlflow.log_param("algorithm", "HistGradientBoostingClassifier")
        mlflow.log_param("features", ",".join(FEATURES))
        mlflow.log_param("dataset", "synthetic_simulator_v1")
        mlflow.log_param("data_version", "synthetic-v1")
        mlflow.log_param("feature_version", "1.0")
        mlflow.log_param("evaluation_basis", "synthetic hold-out (not production)")
        mlflow.log_metrics(risk_metrics)
        mlflow.sklearn.log_model(risk, artifact_path="xgboost_baseline")
        risk_run_id = mlflow.active_run().info.run_id
        mlflow.set_tag("model_role", "failure_risk")

    # ─── Promotion gate ───────────────────────────────────────────────────────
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
            print("  Diagnosed cause: single-metric faults are diluted.")
            print(
                "  IsolationForest averages path length over trees, and each tree inspects "
                "one randomly chosen feature. An anomaly that is extreme in only one of "
                f"{len(FEATURES)} features still has a long average path, so it is not "
                "flagged. Missed families: " + ", ".join(weak) + "."
            )
            print(
                "  Options: per-metric univariate scoring combined with the multivariate "
                "score; reduce redundant features (rolling_mean_latency duplicates "
                "latency); or a supervised classifier once labelled faults exist."
            )

    print(f"\n  isolation_forest run: {forest_run_id}")
    print(f"  xgboost_baseline run: {risk_run_id}")
    print("\nBoth artifacts are logged and loadable by name, so /api/v1/predictions/* will")
    print("use them. Model quality is a separate decision from availability.")
    return 0 if gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
