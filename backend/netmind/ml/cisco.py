"""
Loading for the Cisco IE telemetry dataset.

Source: https://github.com/cisco-ie/telemetry (CDLA-Permissive-1.0).
Real telemetry from a Cisco spine-leaf test network. One CSV row is one sensor sample:

    name (sensor path), time (ns since epoch), EncodingPath, Producer (device), metrics

Only one metric column carries a value per row, so a file is long, not wide.

The modules that use this file:
    scripts/import_cisco_ie.py    sends readings to Kafka or Postgres
    scripts/eda_cisco_ie.py       writes docs/cisco_eda.md
    scripts/train_cisco_model.py  fits and saves a detector
    scripts/evaluate_cisco_ie.py  measures that detector on labelled faults
"""

from __future__ import annotations

import csv
import gzip
import io
import urllib.request
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

REPO_RAW = "https://raw.githubusercontent.com/cisco-ie/telemetry/master/"
DATASETS = {
    "baseline": "0/baseline_no_anomaly.csv.gz",
    "bgp": "2/bgpclear.csv.zip",
    "portflap": "4/portflaptypes.csv.gz",
    "bgp_app": "5/bgpclear_apptraffic_2hourRun.csv.gz",
    "bgp_noapp": "6/bgpclear_no_traffic_2hourRun.csv.gz",
}
TRUTH_FILES = {
    "bgp": "2/bgpclear_ground_truth.txt",
    "portflap": "4/portflap_casedata.txt",
    "bgp_app": "5/bgpclear_apptraffic_event.log",
    "bgp_noapp": "6/bgpclear_no_traffic_event.log",
}
# Files that hold a JSON list of events instead of a table.
JSON_TRUTH = {"bgp_app", "bgp_noapp"}
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "cisco-ie"
RESERVED = {"name", "time", "EncodingPath", "Producer", "node-name", "instance-name"}

# Columns that carry state changes. Each bucket stores the mean of a column over the
# device's sensor paths, so a burst in one path still raises the mean.
SIGNALS = [
    "input-errors",
    "output-errors",
    "input-drops",
    "output-drops",
    "crc-errors",
    "carrier-transitions",
    "routes-counts",
    "active-routes-count",
    "deleted-routes-count",
    "paths-count",
    "total-cpu-one-minute",
    "global__established-neighbors-count-total",
    "global__restart-count",
    "input-data-rate",
    "output-data-rate",
]

# Computed by aggregate_buckets, not read from a column.
DERIVED_FEATURES = ("rows_raw", "link_down_ratio")

# Heavy-tailed counters get a log1p copy. The raw copy stays too, so the model sees both.
LOG_SIGNALS = (
    "input-drops",
    "output-drops",
    "input-data-rate",
    "output-data-rate",
    "routes-counts",
    "active-routes-count",
    "paths-count",
)
# A fault changes the level of these, so the step from the previous bucket is a feature.
DELTA_SIGNALS = (
    "deleted-routes-count",
    "paths-count",
    "routes-counts",
    "input-data-rate",
    "output-data-rate",
    "carrier-transitions",
    "link_down_ratio",
)
# Values of actual-line-state that mean the link is down, not just administratively shut.
DOWN_STATES = {"im-state-down", "down"}
# Largest z-score a single feature may contribute. See zmax().
Z_CAP = 50.0

# The port-flap case file was recorded in Pacific daylight time.
PDT = timezone(timedelta(hours=-7))


def feature_names(signals: list[str]) -> list[str]:
    """Model feature order: every signal column, then the derived features."""
    return [*signals, *DERIVED_FEATURES]


def download(name: str) -> Path:
    """Return the cached file for a dataset name, downloading it once."""
    rel_path = DATASETS.get(name)
    if rel_path is None:
        msg = f"Unknown dataset {name!r}. Choose from {sorted(DATASETS)}."
        raise ValueError(msg)

    target = CACHE_DIR / Path(rel_path).name
    if not target.exists():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(REPO_RAW + rel_path, target)  # noqa: S310 - fixed HTTPS URL
    return target


def download_truth(name: str) -> Path:
    """Return the cached ground-truth or case file for a labelled dataset."""
    rel_path = TRUTH_FILES.get(name)
    if rel_path is None:
        msg = f"No ground-truth file for {name!r}."
        raise ValueError(msg)

    target = CACHE_DIR / Path(rel_path).name
    if not target.exists():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(REPO_RAW + rel_path, target)  # noqa: S310 - fixed HTTPS URL
    return target


@contextmanager
def open_text(path: Path) -> Iterator[io.TextIOBase]:
    """Read a plain, gzip or zip CSV as text, without unpacking it to disk."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            name = next(n for n in archive.namelist() if n.endswith(".csv"))
            with archive.open(name) as raw:
                yield io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
    elif path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as handle:
            yield handle
    else:
        with path.open(encoding="utf-8", errors="replace") as handle:
            yield handle


def iter_rows(path: Path, limit: int | None = None) -> Iterator[dict[str, str]]:
    with open_text(path) as handle:
        reader = csv.DictReader(handle)
        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                break
            yield row


def readings(path: Path, limit: int | None = None) -> Iterator[dict]:
    """Turn sensor rows into NetMind readings, one per metric value."""
    for row in iter_rows(path, limit):
        device = (row.get("Producer") or "").strip()
        raw_time = (row.get("time") or "").strip()
        if not device or not raw_time.isdigit():
            continue

        stamp = datetime.fromtimestamp(int(raw_time) / 1e9, tz=UTC)
        for column, value in row.items():
            if column in RESERVED or not value:
                continue
            try:
                number = float(value)
            except ValueError:
                continue
            yield {
                "device_id": device,
                "timestamp": stamp.isoformat(),
                "metric_name": column,
                "metric_value": number,
            }


def robust_center_scale(block: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Median and scaled MAD per feature.

    Router counters are heavy-tailed: one burst can make the mean and the standard
    deviation useless for every later reading. Median and MAD ignore that burst, so the
    scale stays on the level of normal traffic. Falls back to the standard deviation
    when the MAD is zero.
    """
    center = np.median(block, axis=0)
    mad = np.median(np.abs(block - center), axis=0)
    scale = 1.4826 * mad
    fallback = block.std(axis=0)
    return center, np.where(scale > 1e-12, scale, fallback)


def zmax(x: np.ndarray, stats: dict) -> np.ndarray:
    """Largest robust z-score over the features that have a usable scale."""
    center = np.asarray(stats["center"], dtype=float)
    scale = np.asarray(stats["scale"], dtype=float)
    active = np.asarray(stats.get("active", scale > 0), dtype=bool)
    if not active.any():
        return np.zeros(x.shape[0])

    z = np.abs((x - center) / np.where(scale > 0, scale, 1.0))
    # Cap the score. One near-flat feature with a tiny scale can otherwise reach 1e11 and
    # push every threshold to nonsense. Above this cap the reading is anomalous anyway.
    return np.minimum(z[:, active].max(axis=1), Z_CAP)


def device_baseline(block: np.ndarray, cal: np.ndarray, far: float = 0.01) -> dict:
    """
    Center, scale and anomaly cutoff for one device.

    The cutoff is one threshold on the largest z-score, measured on the calibration
    slice. Per-feature limits would multiply the false-alarm budget by the number of
    features, so the threshold is picked on the combined score instead.
    """
    center, scale = robust_center_scale(block)
    stats: dict = {
        "center": center.tolist(),
        "scale": scale.tolist(),
        "active": (scale > 1e-12).tolist(),
    }
    z_cal = zmax(cal, stats)
    stats["z_threshold"] = float(np.quantile(z_cal, 1.0 - far)) if z_cal.size else 0.0
    return stats


def aggregate_buckets(
    path: Path,
    bucket_seconds: int = 10,
    limit: int | None = None,
) -> tuple[list[tuple[str, int]], dict[tuple[str, int], dict[str, float]], list[str]]:
    """
    One row per (device, time bucket) with the mean of each signal.

    A fault lasts a few minutes, so a one-minute bucket mixes it with normal samples.
    Ten seconds keeps a short event visible in the feature means.

    A signal's mean divides by the number of samples that carried it, not by every row
    in the bucket. Dividing by every row scales the value by the sensor mix instead.
    """
    totals: dict[tuple[str, int], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    seen: dict[tuple[str, int], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    counts: dict[tuple[str, int], int] = defaultdict(int)
    down: dict[tuple[str, int], int] = defaultdict(int)
    state_rows: dict[tuple[str, int], int] = defaultdict(int)
    signals_found: list[str] = []
    bucket_ns = bucket_seconds * 1_000_000_000

    with open_text(path) as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames:
            signals_found = [s for s in SIGNALS if s in reader.fieldnames]

        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                break
            device = (row.get("Producer") or "").strip()
            raw_time = (row.get("time") or "").strip()
            if not device or not raw_time.isdigit():
                continue

            key = (device, int(raw_time) // bucket_ns)
            counts[key] += 1

            # Link state is text, so count it here instead of in the float loop.
            state = (row.get("actual-line-state") or row.get("line-state") or "").strip().lower()
            if state:
                state_rows[key] += 1
                if state in DOWN_STATES:
                    down[key] += 1

            for signal in signals_found:
                try:
                    totals[key][signal] += float(row.get(signal) or "")
                    seen[key][signal] += 1
                except ValueError:
                    continue

    rows: dict[tuple[str, int], dict[str, float]] = {}
    for key, sums in totals.items():
        row = {
            signal: sums.get(signal, 0.0) / seen[key][signal] if seen[key][signal] else 0.0
            for signal in signals_found
        }
        row["rows_raw"] = float(counts[key])
        # Share of interfaces reporting down in this bucket. Zero when the capture has no
        # link-state rows. A port flap or a pulled transceiver raises it.
        states = state_rows.get(key, 0)
        row["link_down_ratio"] = down.get(key, 0) / states if states else 0.0
        rows[key] = row

    return list(rows.keys()), rows, signals_found


def build_features(
    keys: list[tuple[str, int]],
    rows: dict[tuple[str, int], dict[str, float]],
    signals: list[str],
) -> tuple[np.ndarray, list[str]]:
    """
    Turn bucket rows into the model matrix, ordered by device then time.

    Columns: the raw signals, a log1p copy of the heavy-tailed ones, the change from the
    previous bucket of that device, and the derived features. The first bucket of each
    device has a delta of zero, because there is nothing before it.
    """
    ordered = sorted(keys)
    names = [
        *signals,
        *(f"log_{s}" for s in LOG_SIGNALS if s in signals),
        *(f"delta_{s}" for s in DELTA_SIGNALS),
        *DERIVED_FEATURES,
    ]

    x = np.zeros((len(ordered), len(names)))
    previous: dict[str, np.ndarray] = {}

    for i, key in enumerate(ordered):
        device = key[0]
        row = rows[key]
        values = [row.get(name, 0.0) for name in signals]
        logs = [float(np.log1p(max(row.get(s, 0.0), 0.0))) for s in LOG_SIGNALS if s in signals]
        base = np.array(values + logs)
        full = np.concatenate(
            [base, np.zeros(len(DELTA_SIGNALS)), [row["rows_raw"], row["link_down_ratio"]]]
        )

        last = previous.get(device)
        if last is not None:
            start = len(values) + len(logs)
            for j, signal in enumerate(DELTA_SIGNALS):
                full[start + j] = row.get(signal, 0.0) - last[j]

        previous[device] = np.array([row.get(s, 0.0) for s in DELTA_SIGNALS])
        x[i] = full

    return x, names


def split_by_device(
    devices: np.ndarray,
    stamps: np.ndarray,
    labels: np.ndarray,
    train_share: float = 0.4,
    val_share: float = 0.2,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Split by time over the whole capture, so every device uses the same clock.

    Normal buckets: before the 40th percentile of normal time to train, up to the 60th to
    validation, after that to test. Faults before the 60th percentile go to validation,
    later faults go to test. No fault is used to fit.

    Faults are rarely spread evenly, so when a capture has no fault left in test, the
    latest fault event is moved there. Otherwise the model could not be scored on it.
    """
    normal_all = np.flatnonzero(labels == 0)
    if normal_all.size == 0:
        return np.zeros(len(devices), bool), np.zeros(len(devices), bool), labels == 1

    ordered = normal_all[np.argsort(stamps[normal_all])]
    train_end = int(stamps[ordered[int(ordered.size * train_share)]])
    test_start = int(stamps[ordered[int(ordered.size * (train_share + val_share))]])

    train = normal_all[stamps[normal_all] < train_end]
    val = normal_all[(stamps[normal_all] >= train_end) & (stamps[normal_all] < test_start)]
    test = normal_all[stamps[normal_all] >= test_start]

    train_mask = np.zeros(len(devices), dtype=bool)
    val_mask = np.zeros(len(devices), dtype=bool)
    test_mask = np.zeros(len(devices), dtype=bool)
    train_mask[train] = True
    val_mask[val] = True
    test_mask[test] = True

    faulty = np.flatnonzero(labels == 1)
    for idx in faulty:
        if stamps[idx] >= test_start:
            test_mask[idx] = True
        else:
            val_mask[idx] = True

    if faulty.size and not test_mask[faulty].any():
        last = int(faulty[-1])
        group = {last}
        for idx in reversed(faulty[:-1]):
            if stamps[last] - stamps[idx] > 120:
                break
            group.add(int(idx))
            last = int(idx)
        for idx in group:
            val_mask[idx] = False
            test_mask[idx] = True

    return train_mask, val_mask, test_mask


def load_truth(name: str, path: Path | None = None) -> dict[str, list[tuple[int, int]]]:
    """Return device -> list of (start, end) epoch seconds for labelled faults."""
    if name in JSON_TRUTH:
        return _load_json_truth(path or download_truth(name))
    if name == "bgp":
        return _load_bgp_truth(path or download_truth("bgp"))
    if name == "portflap":
        return _load_portflap_truth(path or download_truth("portflap"))
    msg = f"No label parser for {name!r}."
    raise ValueError(msg)


def _load_json_truth(path: Path) -> dict[str, list[tuple[int, int]]]:
    """Read an event log: a JSON list with start_time and end_time in milliseconds."""
    import json

    events = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    windows: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for event in events:
        try:
            start = int(event["start_time"]) // 1000
            end = int(event["end_time"]) // 1000
            device = str(event["host_key"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if device:
            windows[device].append((start, end))
    return dict(windows)


def _load_bgp_truth(path: Path) -> dict[str, list[tuple[int, int]]]:
    windows: dict[str, list[tuple[int, int]]] = defaultdict(list)
    with path.open(encoding="utf-8", errors="replace") as handle:
        for row in csv.DictReader(handle):
            try:
                start = int(float(row["Start"]))
                end = int(float(row["End"]))
            except (KeyError, TypeError, ValueError):
                continue
            windows[row["Node"].strip()].append((start, end))
    return dict(windows)


def _load_portflap_truth(path: Path) -> dict[str, list[tuple[int, int]]]:
    """
    Read the fixed-width case table.

    Columns: Port Flap | Frequency | Telemetry Start | Event Start | Event End |
             Telemetry End | Event Device | Remote Device | Comments | File Name
    Each row is one injected event, so its start and end label the event device.
    """
    windows: dict[str, list[tuple[int, int]]] = defaultdict(list)
    text = path.read_text(encoding="utf-8", errors="replace")

    for line in text.splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 8:
            continue
        device = parts[7]
        if not device or device == "Event Device":
            continue
        try:
            start = _pdt(parts[4])
            end = _pdt(parts[5])
        except ValueError:
            continue
        windows[device].append((int(start.timestamp()), int(end.timestamp())))

    return dict(windows)


def _pdt(text: str) -> datetime:
    return datetime.strptime(text, "%m/%d/%y %H:%M").replace(tzinfo=PDT)
