# Smart Transformer Monitoring System — Dataset Readiness Audit

## Executive summary

**Status: Not ready for supervised Random Forest or XGBoost training.**

The local CSVs contain 527 sensor readings and 16 engineered features, but no
fault-label column. A read-only count against the connected Supabase
`fault_events` table returned **0 rows**. The current backend and ML scripts do
not integrate that table. With no verified labeled examples, a supervised
classifier cannot be trained or evaluated meaningfully.

No datasets, application code, firmware, or database records were modified.
The sensor CSVs and EDA report were read-only inputs. Only the audit report
created by this task was written.

## Inputs inspected

- `backend/ml/data/sensor_readings.csv`
- `backend/ml/data/sensor_readings_features.csv`
- `backend/ml/eda_report.md`
- `backend/ml/analyze_sensor_readings.py`
- `backend/main.py` and the existing ML Python scripts, searched for
  `fault_events` integration
- Supabase `fault_events`, queried read-only for an exact row count

## Available columns

### Source sensor CSV

The source file has **527 records** and these five columns:

| Column | Meaning |
|---|---|
| `id` | Supabase sensor-reading row identifier |
| `temperature` | Temperature reading |
| `voltage` | Voltage reading |
| `current` | Current reading |
| `created_at` | Reading timestamp |

### Feature CSV

The feature file has the same 527 rows and 21 columns total: the five original
columns plus these 16 engineered features:

1. `gap_from_previous_seconds`
2. `temperature_rolling_30s_count`
3. `temperature_rolling_30s_mean`
4. `temperature_rolling_30s_min`
5. `temperature_rolling_30s_max`
6. `temperature_rate_per_minute`
7. `voltage_rolling_30s_count`
8. `voltage_rolling_30s_mean`
9. `voltage_rolling_30s_min`
10. `voltage_rolling_30s_max`
11. `voltage_rate_per_minute`
12. `current_rolling_30s_count`
13. `current_rolling_30s_mean`
14. `current_rolling_30s_min`
15. `current_rolling_30s_max`
16. `current_rate_per_minute`

The rolling features use the trailing 30-second window. Rate features use the
preceding reading and actual elapsed time. The first row has four expected
blank feature values: the previous-sample gap and the three sensor rates of
change. The other engineered feature values are present and finite.

## Data-quality checks

| Check | Source CSV | Feature CSV |
|---|---:|---:|
| Records | 527 | 527 |
| Missing source values | 0 | 0 |
| Missing sensor values | 0 | 0 |
| Missing timestamps | 0 | 0 |
| Duplicate `id` values | 0 | 0 |
| Duplicate sensor/timestamp rows | 0 | 0 |
| Exact duplicate full rows | 0 | 0 |
| Invalid source sensor values or timestamps | 0 | 0 |
| Invalid numeric engineered values | Not applicable | 0 |
| Missing engineered values | Not applicable | 4, expected in first row |
| Fault/label columns | None | None |

The feature CSV retains the original rows. Engineered blanks are not imputed.

## Sensor distributions

Statistics below are calculated from the source CSV; no data was corrected.
IQR candidates are statistical flags, not verified faults.

| Sensor | Unique values | Mean | Median | Standard deviation | Minimum | Maximum | IQR candidates |
|---|---:|---:|---:|---:|---:|---:|---:|
| Temperature | 12 | 28.880019 | 28.870000 | 0.119397 | 28.560000 | 29.250000 | 14 |
| Voltage | 2 | 3.103264 | 3.100000 | 0.004693 | 3.100000 | 3.110000 | 0 |
| Current | 391 | -0.022603 | -0.003100 | 0.049994 | -0.252400 | 0.040200 | 26 |

Current is negative in 264 records, zero in 35, and positive in 228. Negative
current is not automatically a fault label; polarity, sensor offset, noise,
and system behavior must be independently verified.

The very narrow voltage distribution and limited temperature variation may
reflect stable operating conditions, sensor resolution, rounding, or
calibration. The CSV alone cannot distinguish these causes. Confirm the
measurements against the documented sensor setup and trusted instruments.

## Timestamp coverage and sampling gaps

- Coverage: `2026-12-06T17:36:32.711380+00:00` through
  `2026-12-06T18:33:57.634240+00:00`.
- The source CSV is chronological.
- Median interval between readings: **4.264051 seconds**.
- Largest interval: **1194.907754 seconds** (about 19 minutes 55 seconds).
- Intervals exceeding 30 seconds: **1**.

This is a short time span with one substantial gap. Rows sampled seconds apart
are also likely correlated; 527 rows should not be treated as 527 independent
operating scenarios.

## Fault labels and `fault_events` integration

- The source and feature CSVs have **no fault-label column**.
- A read-only exact-count query to Supabase `fault_events` succeeded and
  returned **0 rows**. Therefore the currently available count of verified
  fault labels is **0**.
- The empty query returned no sample rows, so the table's column schema could
  not be confirmed from that response.
- A search of `backend/main.py` and the existing ML Python scripts found no
  `fault_events` read, write, or model-label integration. The inspected backend
  routes read and write `sensor_readings`; they do not supply supervised labels.
- No sensor records were labeled based on thresholds or statistical outliers.

An empty fault-event table does not mean every sensor reading is a confirmed
normal example. Normal periods also need an explicit, trustworthy annotation
process before they can be used as supervised training labels.

## Supervised-model readiness

The dataset is **not suitable for supervised Random Forest or XGBoost training
yet** because:

1. There are zero verified fault labels and no confirmed normal/fault classes.
2. The 527 records cover less than an hour, with a large sampling gap and
   limited operating diversity.
3. Voltage has only two distinct recorded values; temperature has 12. This
   limits evidence about behavior across a broader range of conditions.
4. Nearby measurements are time-correlated, so random row-level train/test
   splitting would risk leakage and overly optimistic evaluation.
5. Rolling features are derived from the same readings; they add useful
   temporal context but do not add independent observations or labels.

Training a classifier now would either be impossible without labels or would
require inventing labels, which this project must not do. Anomaly detection
would be a separate task and would still require a suitable baseline and
validation.

## Additional data required

Before supervised training, collect:

- Longer sensor histories across normal operating loads, startup/shutdown,
  expected environmental conditions, and relevant operating ranges.
- Explicitly confirmed normal intervals and fault episodes, with start/end
  timestamps, fault category, and severity where applicable.
- Evidence for each annotation, such as a qualified operator confirmation,
  controlled test record, maintenance finding, or independent reference
  measurement. Store an unverified state rather than treating an assumption as
  ground truth.
- Sensor identity, units, calibration/reference checks, and configuration
  changes that affect interpretation.
- Sufficient independent examples for each intended class, including
  transitions into and out of a fault; multiple readings from one episode do
  not count as many independent fault events.
- A chronological evaluation plan, preferably separating later time periods
  or entire test episodes/devices from training. Purge overlapping rolling
  windows around split boundaries to prevent time-window leakage.

## Safe normal and low-voltage demonstration collection

1. Record a baseline in normal operation and log the sensor readings, exact
   timestamps, setup, and reference instrument values. Confirm the sensor
   polarity and calibration before interpreting unusual values.
2. If demonstrating faults, use only an isolated, current-limited,
   low-voltage DC bench supply and equipment rated for the circuit. Keep within
   the sensor, ESP32 ADC, wiring, load, and supply specifications.
3. Demonstrate a voltage excursion only by changing a low-voltage DC supply
   within safe component ratings. Record the setpoint and independently
   measured voltage; do not exceed ratings to create a fault.
4. Demonstrate current changes using a rated load and current-limited supply.
   Never intentionally short the supply. Use a properly fused multimeter in
   series, and power down before changing wiring.
5. For temperature demonstrations, use a controlled, modest temperature
   environment and a trusted thermometer. Keep electrical connections and
   non-waterproof electronics dry; do not heat a transformer or electronics
   beyond rated limits.
6. Have a qualified person confirm whether each observed interval represents
   normal behavior or a specific fault. Record the test procedure and
   verification evidence. Do not label rows merely because a threshold or IQR
   rule fired.
7. Do not use 230 V AC, mains electricity, uncontrolled loads, or unsafe
   fault-injection methods for demonstrations.

## Recommended next implementation step

Define and validate the `fault_events` schema and a human-confirmed annotation
workflow before building a training dataset. It should capture event start/end
time, class, verification status and evidence, and associate annotations with
the corresponding sensor time range. Keep unverified events distinguishable
from verified labels; do not infer normal labels from the absence of an event.

After verified labels and broader operating data have accumulated, prepare a
time-aware, episode-separated training/validation split and review the feature
windows for leakage. Do not train Random Forest or XGBoost until those
requirements are met.
