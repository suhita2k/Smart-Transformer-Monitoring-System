import csv
import html
import math
import statistics
from collections import Counter, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ML_DIR = Path(__file__).resolve().parent
SOURCE_PATH = ML_DIR / "data" / "sensor_readings.csv"
FEATURES_PATH = ML_DIR / "data" / "sensor_readings_features.csv"
REPORT_PATH = ML_DIR / "eda_report.md"
PLOTS_DIR = ML_DIR / "plots"
TREND_PLOT_PATH = PLOTS_DIR / "sensor_trends.svg"
DISTRIBUTION_PLOT_PATH = PLOTS_DIR / "sensor_distributions.svg"

INPUT_COLUMNS = ("id", "temperature", "voltage", "current", "created_at")
SENSOR_DEFINITIONS = {
    "temperature": ("Temperature", "°C"),
    "voltage": ("Voltage", "V"),
    "current": ("Current", "A"),
}
ROLLING_WINDOW = timedelta(seconds=30)
MAX_PLOT_LINE_GAP_SECONDS = 30.0
UTC_MAX = datetime.max.replace(tzinfo=timezone.utc)


def parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


def parse_sensor_value(value: Any) -> float | None:
    if value is None or not str(value).strip():
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def read_source_csv() -> list[dict[str, str]]:
    with SOURCE_PATH.open(newline="", encoding="utf-8-sig") as source_file:
        reader = csv.DictReader(source_file)
        if reader.fieldnames is None:
            raise ValueError(f"{SOURCE_PATH} has no CSV header.")
        missing_columns = set(INPUT_COLUMNS).difference(reader.fieldnames)
        if missing_columns:
            raise ValueError(
                "The source CSV is missing required columns: "
                + ", ".join(sorted(missing_columns))
            )
        return list(reader)


def chronological_sort_key(
    item: tuple[int, dict[str, str]],
) -> tuple[bool, datetime, int, int]:
    original_index, record = item
    timestamp = parse_timestamp(record.get("created_at"))
    try:
        record_id = int(record.get("id", ""))
    except (TypeError, ValueError):
        record_id = 0
    return timestamp is None, timestamp or UTC_MAX, record_id, original_index


def sort_records(records: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        record
        for _, record in sorted(enumerate(records), key=chronological_sort_key)
    ]


def quantile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    fraction = position - lower_index
    return (
        sorted_values[lower_index] * (1 - fraction)
        + sorted_values[upper_index] * fraction
    )


def sensor_statistics(
    records: list[dict[str, str]],
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for sensor in SENSOR_DEFINITIONS:
        values = [
            value
            for record in records
            if (value := parse_sensor_value(record.get(sensor))) is not None
        ]
        ordered_values = sorted(values)
        if not ordered_values:
            results[sensor] = {
                "values": [],
                "count": 0,
                "unique": 0,
                "mean": None,
                "median": None,
                "stdev": None,
                "minimum": None,
                "maximum": None,
                "q1": None,
                "q3": None,
                "lower_fence": None,
                "upper_fence": None,
                "outliers": [],
            }
            continue

        q1 = quantile(ordered_values, 0.25)
        q3 = quantile(ordered_values, 0.75)
        iqr = q3 - q1
        lower_fence = q1 - 1.5 * iqr
        upper_fence = q3 + 1.5 * iqr
        outliers = [
            (parse_timestamp(record.get("created_at")), value)
            for record in records
            if (value := parse_sensor_value(record.get(sensor))) is not None
            and (value < lower_fence or value > upper_fence)
        ]

        results[sensor] = {
            "values": values,
            "count": len(values),
            "unique": len(set(values)),
            "mean": statistics.mean(values),
            "median": statistics.median(values),
            "stdev": statistics.stdev(values) if len(values) > 1 else 0.0,
            "minimum": ordered_values[0],
            "maximum": ordered_values[-1],
            "q1": q1,
            "q3": q3,
            "lower_fence": lower_fence,
            "upper_fence": upper_fence,
            "outliers": outliers,
        }
    return results


def data_quality_report(
    records: list[dict[str, str]],
) -> dict[str, Any]:
    missing_counts = {
        column: sum(
            record.get(column) is None or not str(record.get(column)).strip()
            for record in records
        )
        for column in INPUT_COLUMNS
    }

    duplicate_counts = Counter(
        tuple(record.get(column, "") for column in (*SENSOR_DEFINITIONS, "created_at"))
        for record in records
    )
    duplicate_rows = sum(count - 1 for count in duplicate_counts.values() if count > 1)

    invalid_rows = sum(
        parse_timestamp(record.get("created_at")) is None
        or any(
            parse_sensor_value(record.get(sensor)) is None
            for sensor in SENSOR_DEFINITIONS
        )
        for record in records
    )

    parsed_timestamps = [
        parse_timestamp(record.get("created_at"))
        for record in records
    ]
    valid_timestamps = [timestamp for timestamp in parsed_timestamps if timestamp]
    ordered_timestamps = sorted(valid_timestamps)
    intervals = [
        (second - first).total_seconds()
        for first, second in zip(ordered_timestamps, ordered_timestamps[1:])
    ]
    median_interval = statistics.median(intervals) if intervals else None
    long_gaps = [
        interval for interval in intervals
        if interval > MAX_PLOT_LINE_GAP_SECONDS
    ]

    return {
        "missing_counts": missing_counts,
        "duplicate_rows": duplicate_rows,
        "invalid_rows": invalid_rows,
        "valid_timestamps": ordered_timestamps,
        "intervals": intervals,
        "median_interval": median_interval,
        "maximum_interval": max(intervals) if intervals else None,
        "long_gaps": long_gaps,
        "input_chronological": valid_timestamps == ordered_timestamps,
    }


def feature_column_names() -> list[str]:
    columns = ["gap_from_previous_seconds"]
    for sensor in SENSOR_DEFINITIONS:
        columns.extend(
            [
                f"{sensor}_rolling_30s_count",
                f"{sensor}_rolling_30s_mean",
                f"{sensor}_rolling_30s_min",
                f"{sensor}_rolling_30s_max",
                f"{sensor}_rate_per_minute",
            ]
        )
    return columns


def add_time_features(
    records: list[dict[str, str]],
) -> list[dict[str, Any]]:
    windows = {sensor: deque() for sensor in SENSOR_DEFINITIONS}
    previous_sensor_reading: dict[str, tuple[datetime, float] | None] = {
        sensor: None for sensor in SENSOR_DEFINITIONS
    }
    previous_timestamp: datetime | None = None
    featured_records: list[dict[str, Any]] = []

    for record in records:
        timestamp = parse_timestamp(record.get("created_at"))
        featured: dict[str, Any] = dict(record)
        featured["gap_from_previous_seconds"] = ""

        if timestamp is not None and previous_timestamp is not None:
            featured["gap_from_previous_seconds"] = (
                timestamp - previous_timestamp
            ).total_seconds()

        for sensor, window in windows.items():
            value = parse_sensor_value(record.get(sensor))
            feature_names = (
                f"{sensor}_rolling_30s_count",
                f"{sensor}_rolling_30s_mean",
                f"{sensor}_rolling_30s_min",
                f"{sensor}_rolling_30s_max",
                f"{sensor}_rate_per_minute",
            )
            for name in feature_names:
                featured[name] = ""

            if timestamp is None or value is None:
                continue

            while (
                window
                and timestamp - window[0][0] > ROLLING_WINDOW
            ):
                window.popleft()
            window.append((timestamp, value))
            window_values = [sample_value for _, sample_value in window]

            featured[feature_names[0]] = len(window_values)
            featured[feature_names[1]] = statistics.mean(window_values)
            featured[feature_names[2]] = min(window_values)
            featured[feature_names[3]] = max(window_values)

            previous = previous_sensor_reading[sensor]
            if previous is not None:
                elapsed_minutes = (timestamp - previous[0]).total_seconds() / 60
                if elapsed_minutes > 0:
                    featured[feature_names[4]] = (
                        value - previous[1]
                    ) / elapsed_minutes
            previous_sensor_reading[sensor] = (timestamp, value)

        if timestamp is not None:
            previous_timestamp = timestamp
        featured_records.append(featured)

    return featured_records


def write_feature_csv(records: list[dict[str, Any]]) -> None:
    FEATURES_PATH.parent.mkdir(parents=True, exist_ok=True)
    columns = [*INPUT_COLUMNS, *feature_column_names()]
    with FEATURES_PATH.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(records)


def svg_text(
    x: float,
    y: float,
    content: str,
    *,
    size: int = 12,
    anchor: str = "middle",
    color: str = "#334155",
    weight: str = "normal",
) -> str:
    return (
        f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" '
        f'font-family="Arial, sans-serif" font-size="{size}" '
        f'font-weight="{weight}" fill="{color}">{html.escape(content)}</text>'
    )


def number_label(value: float) -> str:
    return f"{value:.5g}"


def render_trend_plot(
    records: list[dict[str, str]],
    stats: dict[str, dict[str, Any]],
) -> None:
    width = 1200
    height = 970
    left = 120
    right = 42
    panel_height = 260
    plot_width = width - left - right
    plot_height = 165
    panel_gap = 24
    first_top = 82
    valid_timestamps = [
        parse_timestamp(record.get("created_at"))
        for record in records
    ]
    valid_timestamps = [timestamp for timestamp in valid_timestamps if timestamp]
    if not valid_timestamps:
        raise ValueError("No valid created_at timestamps are available to plot.")

    start_time = min(valid_timestamps)
    end_time = max(valid_timestamps)
    total_seconds = max((end_time - start_time).total_seconds(), 1.0)
    gap_threshold = MAX_PLOT_LINE_GAP_SECONDS

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        svg_text(width / 2, 32, "Sensor trends from actual CSV readings (UTC)", size=21, weight="bold"),
        svg_text(
            width / 2,
            55,
            "Points are observed readings; trend lines break across gaps over "
            f"{gap_threshold:.0f} seconds. IQR candidates are red.",
            size=12,
            color="#64748b",
        ),
    ]

    for panel_index, (sensor, (label, unit)) in enumerate(SENSOR_DEFINITIONS.items()):
        panel_top = first_top + panel_index * (panel_height + panel_gap)
        plot_top = panel_top + 38
        sensor_stats = stats[sensor]
        sensor_records = [
            (parse_timestamp(record.get("created_at")), parse_sensor_value(record.get(sensor)))
            for record in records
        ]
        points = [
            (timestamp, value)
            for timestamp, value in sensor_records
            if timestamp is not None and value is not None
        ]
        if not points:
            svg.append(svg_text(width / 2, plot_top + 80, f"No valid {label.lower()} readings"))
            continue

        values = [value for _, value in points]
        minimum = min(values)
        maximum = max(values)
        value_range = maximum - minimum
        padding = value_range * 0.08 if value_range else max(abs(minimum) * 0.05, 0.5)
        y_min = minimum - padding
        y_max = maximum + padding

        svg.append(svg_text(left, panel_top + 17, f"{label} ({unit})", anchor="start", size=15, weight="bold"))
        for tick_index in range(5):
            fraction = tick_index / 4
            y = plot_top + plot_height * fraction
            tick_value = y_max - (y_max - y_min) * fraction
            svg.append(
                f'<line x1="{left}" y1="{y:.2f}" x2="{left + plot_width}" '
                f'y2="{y:.2f}" stroke="#e2e8f0" stroke-width="1"/>'
            )
            svg.append(
                svg_text(left - 12, y + 4, number_label(tick_value), anchor="end", size=10, color="#64748b")
            )

        timestamp_ticks = [
            start_time + (end_time - start_time) * (index / 4)
            for index in range(5)
        ]
        for tick_time in timestamp_ticks:
            x = left + (tick_time - start_time).total_seconds() / total_seconds * plot_width
            svg.append(
                f'<line x1="{x:.2f}" y1="{plot_top}" x2="{x:.2f}" '
                f'y2="{plot_top + plot_height}" stroke="#f1f5f9" stroke-width="1"/>'
            )
            svg.append(
                svg_text(x, plot_top + plot_height + 18, tick_time.strftime("%H:%M:%S"), size=10, color="#64748b")
            )

        svg.append(
            f'<line x1="{left}" y1="{plot_top + plot_height}" x2="{left + plot_width}" '
            f'y2="{plot_top + plot_height}" stroke="#64748b" stroke-width="1"/>'
        )

        def point_coordinates(timestamp: datetime, value: float) -> tuple[float, float]:
            x = left + (timestamp - start_time).total_seconds() / total_seconds * plot_width
            y = plot_top + (y_max - value) / (y_max - y_min) * plot_height
            return x, y

        segments: list[list[tuple[datetime, float]]] = []
        current_segment: list[tuple[datetime, float]] = []
        previous_time: datetime | None = None
        for point in points:
            if (
                previous_time is not None
                and (point[0] - previous_time).total_seconds() > gap_threshold
            ):
                if current_segment:
                    segments.append(current_segment)
                current_segment = []
            current_segment.append(point)
            previous_time = point[0]
        if current_segment:
            segments.append(current_segment)

        for segment in segments:
            if len(segment) < 2:
                continue
            commands = []
            for index, (timestamp, value) in enumerate(segment):
                x, y = point_coordinates(timestamp, value)
                commands.append(f"{'M' if index == 0 else 'L'} {x:.2f} {y:.2f}")
            svg.append(
                f'<path d="{" ".join(commands)}" fill="none" stroke="#2563eb" '
                'stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>'
            )

        outlier_values = [
            value
            for _, value in sensor_stats["outliers"]
        ]
        outlier_lookup = Counter(outlier_values)
        for timestamp, value in points:
            x, y = point_coordinates(timestamp, value)
            is_outlier = outlier_lookup[value] > 0
            if is_outlier:
                outlier_lookup[value] -= 1
            fill = "#dc2626" if is_outlier else "#2563eb"
            radius = 3.4 if is_outlier else 2.0
            svg.append(
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius}" fill="{fill}" '
                f'fill-opacity="{0.9 if is_outlier else 0.58}"/>'
            )

        svg.append(
            svg_text(
                left + plot_width / 2,
                plot_top + plot_height + 36,
                "created_at (UTC)",
                size=10,
                color="#64748b",
            )
        )

    svg.append("</svg>")
    TREND_PLOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    TREND_PLOT_PATH.write_text("\n".join(svg), encoding="utf-8")


def histogram(values: list[float], bin_count: int) -> tuple[list[int], float, float]:
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        padding = max(abs(minimum) * 0.05, 0.5)
        return [len(values)], minimum - padding, maximum + padding

    counts = [0] * bin_count
    width = maximum - minimum
    for value in values:
        index = min(bin_count - 1, int((value - minimum) / width * bin_count))
        counts[index] += 1
    return counts, minimum, maximum


def render_distribution_plot(stats: dict[str, dict[str, Any]]) -> None:
    width = 1200
    height = 470
    panel_width = 350
    panel_gap = 40
    panel_left = 55
    plot_top = 105
    plot_height = 260
    plot_width = 310
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        svg_text(width / 2, 36, "Sensor value distributions", size=21, weight="bold"),
        svg_text(width / 2, 60, "Histograms use only finite values from the exported CSV.", size=12, color="#64748b"),
    ]

    for panel_index, (sensor, (label, unit)) in enumerate(SENSOR_DEFINITIONS.items()):
        left = panel_left + panel_index * (panel_width + panel_gap)
        sensor_stats = stats[sensor]
        values = sensor_stats["values"]
        svg.append(svg_text(left + plot_width / 2, 90, f"{label} ({unit})", size=15, weight="bold"))
        if not values:
            svg.append(svg_text(left + plot_width / 2, plot_top + 100, "No valid values"))
            continue

        bin_count = max(1, min(20, len(set(values)), math.ceil(math.sqrt(len(values)))))
        counts, value_min, value_max = histogram(values, bin_count)
        count_max = max(counts) or 1
        y_max = count_max * 1.08

        for tick_index in range(5):
            fraction = tick_index / 4
            y = plot_top + plot_height * (1 - fraction)
            tick_value = y_max * fraction
            svg.append(
                f'<line x1="{left}" y1="{y:.2f}" x2="{left + plot_width}" '
                f'y2="{y:.2f}" stroke="#e2e8f0" stroke-width="1"/>'
            )
            svg.append(
                svg_text(left - 8, y + 4, str(round(tick_value)), anchor="end", size=10, color="#64748b")
            )

        bar_width = plot_width / len(counts)
        for index, count in enumerate(counts):
            bar_height = (count / y_max) * plot_height
            x = left + index * bar_width + 1
            y = plot_top + plot_height - bar_height
            svg.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{max(1, bar_width - 2):.2f}" '
                f'height="{bar_height:.2f}" fill="#2563eb" fill-opacity="0.78"/>'
            )

        svg.append(
            f'<line x1="{left}" y1="{plot_top + plot_height}" x2="{left + plot_width}" '
            f'y2="{plot_top + plot_height}" stroke="#64748b" stroke-width="1"/>'
        )
        svg.append(svg_text(left, plot_top + plot_height + 22, number_label(value_min), anchor="start", size=10, color="#64748b"))
        svg.append(svg_text(left + plot_width, plot_top + plot_height + 22, number_label(value_max), anchor="end", size=10, color="#64748b"))
        svg.append(svg_text(left + plot_width / 2, plot_top + plot_height + 42, "Sensor value", size=10, color="#64748b"))

    svg.append("</svg>")
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    DISTRIBUTION_PLOT_PATH.write_text("\n".join(svg), encoding="utf-8")


def format_stat(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.6f}"


def report_text(
    records: list[dict[str, str]],
    stats: dict[str, dict[str, Any]],
    quality: dict[str, Any],
    feature_columns: list[str],
) -> str:
    valid_timestamps = quality["valid_timestamps"]
    time_span = (
        f"{min(valid_timestamps).isoformat()} to {max(valid_timestamps).isoformat()}"
        if valid_timestamps
        else "unavailable"
    )
    negative_current = sum(
        (value := parse_sensor_value(record.get("current"))) is not None and value < 0
        for record in records
    )
    zero_current = sum(
        (value := parse_sensor_value(record.get("current"))) is not None and value == 0
        for record in records
    )
    positive_current = sum(
        (value := parse_sensor_value(record.get("current"))) is not None and value > 0
        for record in records
    )
    current_valid_count = stats["current"]["count"]
    negative_percent = (
        100 * negative_current / current_valid_count if current_valid_count else 0
    )

    interval_summary = "No valid intervals."
    if quality["intervals"]:
        interval_summary = (
            f"Median {quality['median_interval']:.3f}s; "
            f"maximum {quality['maximum_interval']:.3f}s; "
            f"{len(quality['long_gaps'])} gaps exceeded "
            f"{MAX_PLOT_LINE_GAP_SECONDS:.0f}s."
        )

    lines = [
        "# Sensor readings exploratory analysis",
        "",
        f"- **Source:** `{SOURCE_PATH.relative_to(ML_DIR.parent).as_posix()}` (the exported CSV only)",
        f"- **Rows:** {len(records)} actual readings; no Supabase query or synthetic data was used.",
        f"- **Timestamp coverage:** {time_span}",
        f"- **Input timestamp order:** {'chronological' if quality['input_chronological'] else 'not chronological; sorted for outputs'}",
        f"- **Sampling cadence:** {interval_summary}",
        "",
        "## Data quality",
        "",
        "| Check | Result |",
        "|---|---:|",
        *[
            f"| Missing `{column}` values | {count} |"
            for column, count in quality["missing_counts"].items()
        ],
        f"| Exact duplicate sensor/timestamp rows (excluding `id`) | {quality['duplicate_rows']} |",
        f"| Invalid sensor values or timestamps | {quality['invalid_rows']} |",
        "",
        "Duplicate rows are reported but retained; no input readings were corrected or removed.",
        "",
        "## Sensor distributions",
        "",
        "| Sensor | Valid n | Unique values | Mean | Median | Std. dev. | Min | Max | Q1 | Q3 | IQR candidates |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sensor, (label, unit) in SENSOR_DEFINITIONS.items():
        result = stats[sensor]
        lines.append(
            f"| {label} ({unit}) | {result['count']} | {result['unique']} | "
            f"{format_stat(result['mean'])} | {format_stat(result['median'])} | "
            f"{format_stat(result['stdev'])} | {format_stat(result['minimum'])} | "
            f"{format_stat(result['maximum'])} | {format_stat(result['q1'])} | "
            f"{format_stat(result['q3'])} | {len(result['outliers'])} |"
        )

    lines.extend(
        [
            "",
            "IQR candidates use the conventional 1.5 × IQR fences. They are statistical review candidates, not confirmed faults.",
            "IQR assumes a single distribution; time-clustered candidates can indicate an operating-regime shift rather than isolated bad readings.",
            "",
            "### Unusual readings and calibration checks",
            "",
        ]
    )
    for sensor, (label, unit) in SENSOR_DEFINITIONS.items():
        result = stats[sensor]
        candidates = result["outliers"]
        if not candidates:
            lines.append(f"- **{label}:** no IQR candidates. This does not rule out calibration or resolution issues.")
            continue
        candidate_values = [value for _, value in candidates]
        candidate_times = [timestamp for timestamp, _ in candidates if timestamp]
        time_range = (
            f"{min(candidate_times).isoformat()} to {max(candidate_times).isoformat()}"
            if candidate_times
            else "timestamp unavailable"
        )
        lines.append(
            f"- **{label}:** {len(candidates)} IQR candidates spanning "
            f"{min(candidate_values):.6f}–{max(candidate_values):.6f} {unit}; "
            f"timestamps {time_range}. Check these against a trusted reference "
            "instrument and operating conditions before interpreting them."
        )

    voltage_unique = stats["voltage"]["unique"]
    lines.extend(
        [
            f"- **Voltage resolution:** only {voltage_unique} distinct values occur in the CSV. This may reflect rounding, ADC resolution, or calibration scaling; confirm expected units and compare with a calibrated reference. The data alone cannot identify which explanation applies.",
            "- **Temperature:** IQR candidates may be real thermal changes or effects of sensor placement, response, or calibration. They are not labeled faults.",
            "",
            "## Negative current",
            "",
            f"- Negative: **{negative_current}/{current_valid_count}** ({negative_percent:.1f}%).",
            f"- Zero: **{zero_current}**; positive: **{positive_current}**.",
            f"- Observed range: **{format_stat(stats['current']['minimum'])} to {format_stat(stats['current']['maximum'])} A**; median **{format_stat(stats['current']['median'])} A**.",
            "- Negative values were preserved unchanged. Possible explanations include current-sensor orientation/sign convention, a residual zero offset or noise near zero, or genuine reverse current where the circuit permits it. The correct interpretation depends on the sensor, wiring, and ESP32 calculation; verify with the sensor documentation and a trusted meter before any calibration change.",
            "",
            "## Variation and ML readiness",
            "",
            "- Temperature and voltage have narrow observed ranges; voltage has very few distinct values. Current has more variation, including both negative and positive readings.",
            "- These 527 rows cover less than an hour and contain no verified fault labels. This is not sufficient evidence for a useful supervised fault classifier. Derived time features do not add independent observations or labels.",
            "- Collect longer histories across varied operating conditions and obtain time-aligned, confirmed normal/fault events before training. Keep a chronological holdout for evaluation.",
            "",
            "## Time-based feature preparation",
            "",
            "The feature CSV retains the original columns and adds:",
            "",
            *[f"- `{column}`" for column in feature_columns],
            "",
            "Rolling statistics use a trailing 30-second window ending at each observation, including the current valid reading. Rate of change is the difference from the preceding valid sensor reading divided by the actual elapsed time in minutes. `gap_from_previous_seconds` makes irregular intervals visible. Features remain blank when the needed value or timestamp is invalid; no imputation, correction, or labels are added.",
            "",
            f"Trend lines break across gaps greater than {MAX_PLOT_LINE_GAP_SECONDS:.0f} seconds; plotted points and distributions come directly from the CSV.",
            "",
            "## Generated files",
            "",
            f"- `{FEATURES_PATH.relative_to(ML_DIR).as_posix()}`",
            f"- `{REPORT_PATH.name}`",
            f"- `{TREND_PLOT_PATH.relative_to(ML_DIR).as_posix()}`",
            f"- `{DISTRIBUTION_PLOT_PATH.relative_to(ML_DIR).as_posix()}`",
            "",
            "No model was trained and no fault labels were created.",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    source_records = read_source_csv()
    records = sort_records(source_records)
    stats = sensor_statistics(records)
    quality = data_quality_report(source_records)
    feature_columns = feature_column_names()
    featured_records = add_time_features(records)

    write_feature_csv(featured_records)
    render_trend_plot(records, stats)
    render_distribution_plot(stats)
    REPORT_PATH.write_text(
        report_text(records, stats, quality, feature_columns),
        encoding="utf-8",
    )

    print(f"Source records analyzed: {len(records)}")
    print(f"Missing values by column: {quality['missing_counts']}")
    print(f"Exact duplicate rows: {quality['duplicate_rows']}")
    print(f"Invalid rows: {quality['invalid_rows']}")
    print(f"Time features added: {len(feature_columns)}")
    print(f"Feature dataset: {FEATURES_PATH}")
    print(f"Analysis report: {REPORT_PATH}")
    print(f"Trend plot: {TREND_PLOT_PATH}")
    print(f"Distribution plot: {DISTRIBUTION_PLOT_PATH}")


if __name__ == "__main__":
    main()
