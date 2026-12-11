from __future__ import annotations

import csv
import math
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import supabase

TABLE_NAME = "sensor_readings"
PAGE_SIZE = 1000
CSV_COLUMNS = ("id", "temperature", "voltage", "current", "created_at")
SENSOR_COLUMNS = ("temperature", "voltage", "current")
DUPLICATE_COLUMNS = (*SENSOR_COLUMNS, "created_at")
OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "sensor_readings.csv"
UTC_MAX = datetime.max.replace(tzinfo=timezone.utc)


def fetch_sensor_readings() -> tuple[list[dict[str, Any]], int]:
    latest_id_result = (
        supabase.table(TABLE_NAME)
        .select("id")
        .order("id", desc=True)
        .limit(1)
        .execute()
    )
    if not latest_id_result.data:
        return [], 0

    # Bound this export so new ESP32 inserts do not shift the remaining pages.
    high_water_id = latest_id_result.data[0]["id"]
    last_id = None
    records: list[dict[str, Any]] = []
    page_count = 0

    while True:
        query = (
            supabase.table(TABLE_NAME)
            .select("id,temperature,voltage,current,created_at")
            .lte("id", high_water_id)
        )
        if last_id is not None:
            query = query.gt("id", last_id)

        page = query.order("id").limit(PAGE_SIZE).execute().data or []
        if not page:
            break

        records.extend(page)
        page_count += 1
        last_id = page[-1]["id"]
        if len(page) < PAGE_SIZE:
            break

    return records, page_count


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def missing_value_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    return {
        column: sum(is_missing(record.get(column)) for record in records)
        for column in CSV_COLUMNS
    }


def invalid_record_count(records: list[dict[str, Any]]) -> int:
    invalid_count = 0
    for record in records:
        has_invalid_sensor = any(
            finite_number(record.get(column)) is None for column in SENSOR_COLUMNS
        )
        if has_invalid_sensor or parse_timestamp(record.get("created_at")) is None:
            invalid_count += 1
    return invalid_count


def duplicate_record_count(records: list[dict[str, Any]]) -> int:
    def marker(value: Any) -> Any:
        if isinstance(value, float) and math.isnan(value):
            return "NaN"
        return value

    payload_counts = Counter(
        tuple(marker(record.get(column)) for column in DUPLICATE_COLUMNS)
        for record in records
    )
    return sum(count - 1 for count in payload_counts.values() if count > 1)


def sort_chronologically(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def sort_key(item: tuple[int, dict[str, Any]]) -> tuple[bool, datetime, int, int]:
        original_index, record = item
        timestamp = parse_timestamp(record.get("created_at"))
        try:
            record_id = int(record.get("id"))
        except (TypeError, ValueError):
            record_id = 0
        return (
            timestamp is None,
            timestamp or UTC_MAX,
            record_id,
            original_index,
        )

    return [
        record
        for _, record in sorted(enumerate(records), key=sort_key)
    ]


def csv_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def export_csv(records: list[dict[str, Any]]) -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            newline="",
            encoding="utf-8",
            dir=OUTPUT_PATH.parent,
            prefix=".sensor_readings.",
            suffix=".tmp",
            delete=False,
        ) as output_file:
            temporary_path = Path(output_file.name)
            writer = csv.DictWriter(output_file, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for record in records:
                writer.writerow(
                    {
                        column: csv_value(record.get(column))
                        for column in CSV_COLUMNS
                    }
                )

        os.replace(temporary_path, OUTPUT_PATH)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def print_report(records: list[dict[str, Any]], page_count: int) -> None:
    missing_counts = missing_value_counts(records)
    print(f"Records retrieved from Supabase: {len(records)}")
    print(f"Pages retrieved: {page_count}")
    print("Missing values by column:")
    for column, count in missing_counts.items():
        print(f"  {column}: {count}")
    print(
        "Exact duplicate sensor/timestamp records "
        f"(excluding the unique id): {duplicate_record_count(records)}"
    )
    print(f"Invalid readings (non-finite sensor value or invalid timestamp): "
          f"{invalid_record_count(records)}")
    print("Sensor summary statistics (finite numeric values):")

    for column in SENSOR_COLUMNS:
        values = [
            number
            for record in records
            if (number := finite_number(record.get(column))) is not None
        ]
        if not values:
            print(f"  {column}: no valid values")
            continue
        print(
            f"  {column}: count={len(values)}, min={min(values):.6f}, "
            f"max={max(values):.6f}, average={sum(values) / len(values):.6f}"
        )
    print(f"CSV exported to: {OUTPUT_PATH}")


def main() -> None:
    records, page_count = fetch_sensor_readings()
    chronologically_sorted = sort_chronologically(records)
    export_csv(chronologically_sorted)
    print_report(chronologically_sorted, page_count)


if __name__ == "__main__":
    main()
