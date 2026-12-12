# Likely interview questions

Answers you can defend from the code and the results.

**1. What problem did you solve?**
Detect injected faults in switch telemetry. The data has real labels for BGP clears and
port flaps, so I could measure detection, not just fit a model.

**2. Why not accuracy?**
Almost every bucket is normal. A model that says "normal" every time gets 99% accuracy and
is useless. I report recall on faults, false alarms, and event precision.

**3. Why event-level scores?**
A BGP clear lasts about 8 seconds. A 10-second bucket often holds no fault at all. A
per-bucket F1 then looks bad for a detector that does find the fault. I merge nearby hits
into one alert, match alerts to faults, and report event recall, false alerts per hour and
time to alert.

**4. How did you split the data?**
By time, over the whole capture: first 40% train, next 20% validation, last 40% test.
Faults go to validation or test by their start time. No fault bucket is used to fit. That
measures future data, not a random shuffle.

**5. Why 40/20/40 and not 80/10/10?**
The captures are short, and faults are rare. A 10% test part held two or three faults. I
took a larger test part and kept 40% for fitting, which is still thousands of buckets.
I traded training rows for a measurable test.

**6. Where did you use validation?**
To choose the fusion rule and the cutoff: z-score, Isolation Forest, or either, at four
false-alarm targets, ranked by validation PR-AUC under a 5% false-alarm limit. The test
part was not touched. All four captures chose the forest at 1%.

**7. Why Isolation Forest?**
Faults are rare and labels are few. The forest learns the shape of normal traffic without
labels. The robust z baseline is a second view: it catches a single signal that jumps.
Validation showed the forest alone was the stable choice.

**8. Why log1p and deltas?**
Counters are heavy-tailed: one route flush moves `deleted-routes-count` by orders of
magnitude. `log1p` compresses that. Deltas show a step from the previous bucket, which is
what a fault looks like.

**9. Why a z-score cap?**
One near-flat feature produced a z-score of 2e11. That pushed the threshold so high that
nothing fired. I cap each z at 50. Above that, the reading is anomalous anyway.

**10. Why 0.6 false alerts per hour, not zero?**
At a 1% false-alarm setting, the detector alerts on about 1% of normal buckets. Alerts
merge, so that becomes 0.6 per hour across four captures. The trade-off curve shows 0.1
per hour at a 0.5% cutoff, for 9 instead of 12 faults.

**11. Event precision is 0.27. Is that good?**
No. About three of four alarms do not match a fault. For monitoring that is noisy. The
0.5% cutoff gives precision 0.69. The next step is a second-stage check on the alert, for
example require two signals to move together.

**12. Why is port flap weak?**
A flap changes one port for seconds. I score per device, so one port among about 17 is a
small average. The same switch also flaps all hour in that capture, so the feature sits in
its normal range. I say this plainly, and I show that ROC-AUC is 0.90, so the ranking has
signal even when the cutoff misses.

**13. What would you do next?**
Score per interface series instead of per device. Use a shorter window. Add more captures
so a 1% rate is trustworthy. Add a second-stage check to cut false alerts.

**14. What did you test?**
21 unit tests for the loader and the split: gzip and zip reading, one reading per metric,
bucket means per signal count, link-down counting, both label parsers, PDT to epoch,
JSON event logs, feature building, and the rule that no fault enters the fit.

**15. What was the hardest bug?**
Dividing each metric by the bucket row count instead of its own sample count. That hid
events, because a signal with few samples was scaled down. The other was a constant
feature that got a fake unit scale, so every row looked anomalous.
