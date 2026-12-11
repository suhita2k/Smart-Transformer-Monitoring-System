# Sensor readings exploratory analysis

- **Source:** `ml/data/sensor_readings.csv` (the exported CSV only)
- **Rows:** 527 actual readings; no Supabase query or synthetic data was used.
- **Timestamp coverage:** 2026-12-06T17:36:32.711380+00:00 to 2026-12-06T18:33:57.634240+00:00
- **Input timestamp order:** chronological
- **Sampling cadence:** Median 4.264s; maximum 1194.908s; 1 gaps exceeded 30s.

## Data quality

| Check | Result |
|---|---:|
| Missing `id` values | 0 |
| Missing `temperature` values | 0 |
| Missing `voltage` values | 0 |
| Missing `current` values | 0 |
| Missing `created_at` values | 0 |
| Exact duplicate sensor/timestamp rows (excluding `id`) | 0 |
| Invalid sensor values or timestamps | 0 |

Duplicate rows are reported but retained; no input readings were corrected or removed.

## Sensor distributions

| Sensor | Valid n | Unique values | Mean | Median | Std. dev. | Min | Max | Q1 | Q3 | IQR candidates |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Temperature (°C) | 527 | 12 | 28.880019 | 28.870000 | 0.119397 | 28.560000 | 29.250000 | 28.810000 | 28.940000 | 14 |
| Voltage (V) | 527 | 2 | 3.103264 | 3.100000 | 0.004693 | 3.100000 | 3.110000 | 3.100000 | 3.110000 | 0 |
| Current (A) | 527 | 391 | -0.022603 | -0.003100 | 0.049994 | -0.252400 | 0.040200 | -0.042800 | 0.012750 | 26 |

IQR candidates use the conventional 1.5 × IQR fences. They are statistical review candidates, not confirmed faults.
IQR assumes a single distribution; time-clustered candidates can indicate an operating-regime shift rather than isolated bad readings.

### Unusual readings and calibration checks

- **Temperature:** 14 IQR candidates spanning 28.560000–29.250000 °C; timestamps 2026-12-06T17:58:01.442292+00:00 to 2026-12-06T18:10:36.588316+00:00. Check these against a trusted reference instrument and operating conditions before interpreting them.
- **Voltage:** no IQR candidates. This does not rule out calibration or resolution issues.
- **Current:** 26 IQR candidates spanning -0.252400–-0.131200 A; timestamps 2026-12-06T18:10:28.023953+00:00 to 2026-12-06T18:16:00.146765+00:00. Check these against a trusted reference instrument and operating conditions before interpreting them.
- **Voltage resolution:** only 2 distinct values occur in the CSV. This may reflect rounding, ADC resolution, or calibration scaling; confirm expected units and compare with a calibrated reference. The data alone cannot identify which explanation applies.
- **Temperature:** IQR candidates may be real thermal changes or effects of sensor placement, response, or calibration. They are not labeled faults.

## Negative current

- Negative: **264/527** (50.1%).
- Zero: **35**; positive: **228**.
- Observed range: **-0.252400 to 0.040200 A**; median **-0.003100 A**.
- Negative values were preserved unchanged. Possible explanations include current-sensor orientation/sign convention, a residual zero offset or noise near zero, or genuine reverse current where the circuit permits it. The correct interpretation depends on the sensor, wiring, and ESP32 calculation; verify with the sensor documentation and a trusted meter before any calibration change.

## Variation and ML readiness

- Temperature and voltage have narrow observed ranges; voltage has very few distinct values. Current has more variation, including both negative and positive readings.
- These 527 rows cover less than an hour and contain no verified fault labels. This is not sufficient evidence for a useful supervised fault classifier. Derived time features do not add independent observations or labels.
- Collect longer histories across varied operating conditions and obtain time-aligned, confirmed normal/fault events before training. Keep a chronological holdout for evaluation.

## Time-based feature preparation

The feature CSV retains the original columns and adds:

- `gap_from_previous_seconds`
- `temperature_rolling_30s_count`
- `temperature_rolling_30s_mean`
- `temperature_rolling_30s_min`
- `temperature_rolling_30s_max`
- `temperature_rate_per_minute`
- `voltage_rolling_30s_count`
- `voltage_rolling_30s_mean`
- `voltage_rolling_30s_min`
- `voltage_rolling_30s_max`
- `voltage_rate_per_minute`
- `current_rolling_30s_count`
- `current_rolling_30s_mean`
- `current_rolling_30s_min`
- `current_rolling_30s_max`
- `current_rate_per_minute`

Rolling statistics use a trailing 30-second window ending at each observation, including the current valid reading. Rate of change is the difference from the preceding valid sensor reading divided by the actual elapsed time in minutes. `gap_from_previous_seconds` makes irregular intervals visible. Features remain blank when the needed value or timestamp is invalid; no imputation, correction, or labels are added.

Trend lines break across gaps greater than 30 seconds; plotted points and distributions come directly from the CSV.

## Generated files

- `data/sensor_readings_features.csv`
- `eda_report.md`
- `plots/sensor_trends.svg`
- `plots/sensor_distributions.svg`

No model was trained and no fault labels were created.
