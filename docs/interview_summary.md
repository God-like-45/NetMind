# Cisco IE telemetry: detecting injected faults

One page. Numbers are from `backend/models/cisco-ie/benchmark.json`.

## Problem

Detect faults in router telemetry. The data is the Cisco IE dataset: 15 switches, one
sample every 3 to 4 seconds, many metrics per device. Labels exist for BGP clears and
port flaps.

## Data

| Capture | Faults | Truth file |
|---|---|---|
| 2017 BGP clear | 11 | CSV table |
| 2018 BGP clear, app traffic | 12 | JSON event log |
| 2018 BGP clear, no app traffic | 12 | JSON event log |
| 2017 port flap | 6 | case table |

Bucket: 10 seconds per device.

## Features (31)

15 raw signals. 7 `log1p` copies for heavy-tailed counters. 7 deltas from the previous
bucket. Bucket row count. Share of links down (`link_down_ratio`).

## Split

By time over the whole capture: 40% train, 20% validation, last 40% test. Faults go to
validation or test by time. No fault bucket is used to fit. 16 faults land in test.

## Model

Isolation Forest plus a robust z-score baseline per device. Validation picked the forest
at a 1% false-alarm target, by PR-AUC under a 5% false-alarm limit.

## Result

| Metric | Value |
|---|---|
| Faults found | 12 / 16 (75%) |
| False alerts | 0.6 per hour |
| Median time to alert | 9 seconds |
| Event precision | 0.27 |
| ROC-AUC | 0.71 pooled, 0.71 to 0.96 per capture |
| Bucket F1 | 0.15 |

Trade-off: at 0.5% false alarms, 9 of 16 faults and precision 0.69, about one false alert
every 10 hours.

## Limits

- Bucket F1 is low because a fault lasts about 8 seconds and a bucket lasts 10.
- Port flap is weak. One test fault found, no alert matched its window.
- Two of five 2017 BGP faults are missed at every cutoff.
- The baseline-hour model does not transfer to a later session.

## Next

Per-interface series, not per-device averages. A 30-second rolling window. More captures
to trust a 1% rate.

## Reproduce

```
cd backend
python scripts/eda_cisco_ie.py --limit 1000000
python scripts/benchmark_cisco.py
python scripts/benchmark_cisco.py --sweep
pytest tests/unit/test_cisco_data.py -q
```
