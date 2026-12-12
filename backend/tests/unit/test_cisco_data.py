"""Tests for the Cisco IE loader in netmind.ml.cisco.

Covers the pieces the training and evaluation scripts depend on: opening gzip and zip
files, turning sensor rows into readings, bucketing, link-state counting and the fault
label parsers. No network access and no real dataset files are used.
"""

from __future__ import annotations

import gzip
import json
import zipfile

import numpy as np
import pytest
from netmind.ml.cisco import (
    aggregate_buckets,
    device_baseline,
    feature_names,
    load_truth,
    open_text,
    readings,
    zmax,
)

HEADER = "name,time,EncodingPath,Producer,input-errors,input-drops,actual-line-state,slow\n"
BASE_TIME = 1498754414_000_000_000


def _csv(*rows: str) -> str:
    return HEADER + "".join(row + "\n" for row in rows)


def _row(
    producer: str = "spine1",
    offset_s: int = 0,
    metric: str = "input-errors",
    value: str = "1",
    state: str = "",
) -> str:
    fields = {
        "name": "fib/drops",
        "time": str(BASE_TIME + offset_s * 1_000_000_000),
        "EncodingPath": "fib/drops",
        "Producer": producer,
        "input-errors": "",
        "input-drops": "",
        "actual-line-state": state,
        "slow": "",
    }
    fields[metric] = value
    return ",".join(fields.values())


def test_readings_make_one_reading_per_metric_value(tmp_path):
    path = tmp_path / "small.csv.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write(_csv(_row(metric="input-errors", value="3")))

    items = list(readings(path))

    assert len(items) == 1
    assert items[0]["device_id"] == "spine1"
    assert items[0]["metric_name"] == "input-errors"
    assert items[0]["metric_value"] == 3.0
    assert items[0]["timestamp"].startswith("2017-06-29T16:40:14")


def test_readings_skip_text_and_empty_cells(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(
        _csv(
            _row(metric="actual-line-state", value="im-state-up"),
            _row(metric="input-drops", value=""),
        ),
        encoding="utf-8",
    )

    assert list(readings(path)) == []


def test_readings_skip_rows_without_time(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(_csv(_row().replace(str(BASE_TIME), "not-a-time")), encoding="utf-8")
    assert list(readings(path)) == []


def test_open_text_reads_zip_without_unpacking(tmp_path):
    path = tmp_path / "small.csv.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("small.csv", _csv(_row()))
        archive.writestr("__MACOSX/._small.csv", "junk")

    with open_text(path) as handle:
        text = handle.read()

    assert text.startswith("name,time,")


def test_open_text_reads_plain_file(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(_csv(_row()), encoding="utf-8")
    with open_text(path) as handle:
        assert "spine1" in handle.read()


def test_aggregate_buckets_means_each_signal_on_its_own_count(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(
        _csv(
            _row(offset_s=0, metric="input-errors", value="2"),
            _row(offset_s=1, metric="input-errors", value="4"),
            _row(offset_s=2, metric="input-drops", value="10"),
        ),
        encoding="utf-8",
    )

    keys, rows, signals = aggregate_buckets(path, bucket_seconds=10)

    assert signals == ["input-errors", "input-drops"]
    assert len(keys) == 1
    row = rows[keys[0]]
    assert row["input-errors"] == pytest.approx(3.0)
    # One sample, not three: dividing by every row would give 3.33.
    assert row["input-drops"] == pytest.approx(10.0)
    assert row["rows_raw"] == 3.0


def test_aggregate_buckets_splits_devices_and_time(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(
        _csv(
            _row(producer="spine1", offset_s=0),
            _row(producer="spine2", offset_s=0),
            _row(producer="spine1", offset_s=30),
        ),
        encoding="utf-8",
    )

    keys, _rows, _signals = aggregate_buckets(path, bucket_seconds=10)

    assert len(keys) == 3
    assert {device for device, _ in keys} == {"spine1", "spine2"}


def test_aggregate_buckets_counts_down_links(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(
        _csv(
            _row(offset_s=0, metric="slow", value="1", state="im-state-up"),
            _row(offset_s=1, metric="slow", value="1", state="im-state-up"),
            _row(offset_s=2, metric="slow", value="1", state="im-state-up"),
            _row(offset_s=3, metric="slow", value="1", state="im-state-down"),
        ),
        encoding="utf-8",
    )

    keys, rows, _signals = aggregate_buckets(path, bucket_seconds=10)

    assert rows[keys[0]]["link_down_ratio"] == pytest.approx(0.25)


def test_aggregate_buckets_link_ratio_is_zero_without_state_rows(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(_csv(_row(metric="input-errors", value="1")), encoding="utf-8")

    keys, rows, _signals = aggregate_buckets(path, bucket_seconds=10)
    assert rows[keys[0]]["link_down_ratio"] == 0.0


def test_admin_down_is_not_counted_as_link_down(tmp_path):
    path = tmp_path / "small.csv"
    path.write_text(
        _csv(_row(metric="slow", value="1", state="im-state-admindown")), encoding="utf-8"
    )

    keys, rows, _signals = aggregate_buckets(path, bucket_seconds=10)
    assert rows[keys[0]]["link_down_ratio"] == 0.0


def test_feature_names_put_derived_features_last():
    assert feature_names(["a", "b"]) == ["a", "b", "rows_raw", "link_down_ratio"]


def test_load_bgp_truth_reads_node_and_window(tmp_path):
    path = tmp_path / "truth.txt"
    path.write_text(
        "Node,Host,Start,End,Event,Type\n"
        "leaf1,None,1498754414,1498754597,clearBGP,single\n"
        "leaf1,None,1498754654,1498754843,clearBGP,single\n",
        encoding="utf-8",
    )

    windows = load_truth("bgp", path)

    assert windows == {"leaf1": [(1498754414, 1498754597), (1498754654, 1498754843)]}


def test_load_portflap_truth_parses_case_table(tmp_path):
    path = tmp_path / "case.txt"
    path.write_text(
        "| Port Flap | Frequency | Telemetry Start | Event Start | Event End | "
        "Telemetry End | Event Device | Remote Device | Comments | File |\n"
        "| pull transceiver | | | 9/1/17 10:15 | 9/1/17 10:19 | | spine2 | leaf3 | x | y |\n",
        encoding="utf-8",
    )

    windows = load_truth("portflap", path)

    # 10:15 Pacific daylight time is 17:15 UTC.
    assert windows == {"spine2": [(1504286100, 1504286340)]}


def test_load_truth_rejects_unknown_dataset():
    with pytest.raises(ValueError, match="No label parser"):
        load_truth("baseline")


def test_device_baseline_ignores_flat_features():
    block = np.array([[0.0, 5.0], [0.0, 5.0], [0.0, 6.0], [0.0, 4.0]])

    stats = device_baseline(block, block, far=0.01)

    assert stats["active"] == [False, True]
    assert zmax(np.array([[0.0, 5.0]]), stats)[0] == pytest.approx(0.0)


def test_device_baseline_flags_a_jump_in_an_active_feature():
    rng = np.random.default_rng(0)
    block = np.column_stack([rng.normal(10.0, 1.0, 200), np.zeros(200)])

    stats = device_baseline(block, block, far=0.01)

    assert zmax(np.array([[10.0, 0.0]]), stats)[0] < stats["z_threshold"]
    assert zmax(np.array([[30.0, 0.0]]), stats)[0] > stats["z_threshold"]


def test_device_baseline_survives_a_single_heavy_outlier():
    block = np.zeros((50, 1))
    block[0] = 1e9  # one burst, as router counters often show

    stats = device_baseline(block, block, far=0.01)

    # Median and MAD ignore the burst, so a normal value does not look anomalous.
    assert zmax(np.array([[0.0]]), stats)[0] == pytest.approx(0.0)


def test_build_features_adds_log_delta_and_derived_columns():
    from netmind.ml.cisco import build_features

    keys = [("a", 10), ("a", 11), ("b", 10)]
    rows = {
        ("a", 10): {"input-drops": 0.0, "rows_raw": 2.0, "link_down_ratio": 0.0},
        ("a", 11): {"input-drops": 3.0, "rows_raw": 4.0, "link_down_ratio": 0.5},
        ("b", 10): {"input-drops": 0.0, "rows_raw": 1.0, "link_down_ratio": 0.0},
    }

    x, names = build_features(keys, rows, ["input-drops"])

    assert names == [
        "input-drops",
        "log_input-drops",
        "delta_deleted-routes-count",
        "delta_paths-count",
        "delta_routes-counts",
        "delta_input-data-rate",
        "delta_output-data-rate",
        "delta_carrier-transitions",
        "delta_link_down_ratio",
        "rows_raw",
        "link_down_ratio",
    ]
    # Sorted keys: a/10, a/11, b/10. The first bucket of each device has delta 0.
    assert x[0, names.index("delta_link_down_ratio")] == pytest.approx(0.0)
    assert x[1, names.index("delta_link_down_ratio")] == pytest.approx(0.5)
    assert x[2, names.index("delta_link_down_ratio")] == pytest.approx(0.0)
    assert x[1, names.index("log_input-drops")] == pytest.approx(np.log1p(3.0))


def test_split_by_device_keeps_faults_out_of_train_and_validation():
    from netmind.ml.cisco import split_by_device

    devices = np.array(["a"] * 50 + ["b"] * 50)
    stamps = np.arange(100)
    labels = np.zeros(100, dtype=int)
    labels[8] = 1
    labels[58] = 1
    faulty = np.flatnonzero(labels == 1)

    train, val, test = split_by_device(devices, stamps, labels)

    assert not train[labels == 1].any()
    # The split is by time over the whole capture; no fault is used to fit.
    assert test[labels == 1].sum() >= 1
    assert train.sum() + val.sum() + test.sum() == 100
    assert set(train.nonzero()[0]) & set(faulty.tolist()) == set()


def test_load_json_truth_reads_millisecond_events(tmp_path):
    path = tmp_path / "events.log"
    path.write_text(
        json.dumps(
            [
                {
                    "start_time": 1519090293609,
                    "end_time": 1519090301447,
                    "host_key": "leaf3",
                    "event_key": "clear_bgp",
                }
            ]
        ),
        encoding="utf-8",
    )

    windows = load_truth("bgp_app", path)

    assert windows == {"leaf3": [(1519090293, 1519090301)]}
