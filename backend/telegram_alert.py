import json
import logging
import math
import os
import re
import threading
from copy import deepcopy
from collections import deque
from urllib.error import URLError
from urllib.request import Request, urlopen

logger = logging.getLogger("uvicorn.error")

TEMPERATURE_WARNING_C = 30.0
TEMPERATURE_CRITICAL_C = 40.0
VOLTAGE_WARNING_MIN = 11.4
VOLTAGE_WARNING_MAX = 12.6
VOLTAGE_CRITICAL_MIN = 10.8
VOLTAGE_CRITICAL_MAX = 13.2
CURRENT_WARNING_MAX = 5.0
CURRENT_CRITICAL_MAX = 8.0
TELEGRAM_API_TIMEOUT_SECONDS = 5
TELEGRAM_API_RESPONSE_LIMIT = 65_536

DEFAULT_THRESHOLDS = {
    "voltage": {
        "warningMin": VOLTAGE_WARNING_MIN,
        "warningMax": VOLTAGE_WARNING_MAX,
        "criticalMin": VOLTAGE_CRITICAL_MIN,
        "criticalMax": VOLTAGE_CRITICAL_MAX,
    },
    "current": {
        "warningMax": CURRENT_WARNING_MAX,
        "criticalMax": CURRENT_CRITICAL_MAX,
    },
    "temperature": {
        "warningMax": TEMPERATURE_WARNING_C,
        "criticalMax": TEMPERATURE_CRITICAL_C,
    },
}

_BOT_TOKEN_PATTERN = re.compile(r"[0-9]+:[A-Za-z0-9_-]{20,}")
_CHAT_ID_PATTERN = re.compile(r"(?:-?[0-9]{1,20}|@[A-Za-z0-9_]{5,32})")


class TelegramAlertError(RuntimeError):
    pass


def _configuration(*, require_chat_id: bool) -> tuple[str, str | None]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not _BOT_TOKEN_PATTERN.fullmatch(token):
        raise TelegramAlertError(
            "TELEGRAM_BOT_TOKEN is missing or has an invalid format."
        )

    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if require_chat_id and not _CHAT_ID_PATTERN.fullmatch(chat_id):
        raise TelegramAlertError(
            "TELEGRAM_CHAT_ID is missing or has an invalid format."
        )
    return token, chat_id or None


def _telegram_request(
    token: str,
    method: str,
    payload: dict | None = None,
) -> dict:
    request_data = (
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if payload is not None
        else None
    )
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=request_data,
        headers={"Content-Type": "application/json"} if request_data else {},
        method="POST" if request_data else "GET",
    )

    try:
        with urlopen(request, timeout=TELEGRAM_API_TIMEOUT_SECONDS) as response:
            response_data = response.read(TELEGRAM_API_RESPONSE_LIMIT + 1)
    except (URLError, OSError, TimeoutError):
        raise TelegramAlertError("Telegram API request failed.") from None

    if len(response_data) > TELEGRAM_API_RESPONSE_LIMIT:
        raise TelegramAlertError("Telegram API returned an oversized response.")

    try:
        result = json.loads(response_data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TelegramAlertError("Telegram API returned an invalid response.") from None

    if not isinstance(result, dict) or result.get("ok") is not True:
        raise TelegramAlertError("Telegram API rejected the request.")
    return result


def check_telegram_connection() -> dict:
    token, _ = _configuration(require_chat_id=False)
    response = _telegram_request(token, "getMe")
    bot = response.get("result")
    if not isinstance(bot, dict):
        raise TelegramAlertError("Telegram API returned invalid bot information.")
    return {
        key: bot[key]
        for key in ("id", "is_bot", "first_name", "username")
        if key in bot
    }


def send_telegram_message(message: str) -> None:
    if not isinstance(message, str) or not message.strip() or len(message) > 4096:
        raise TelegramAlertError("Telegram message is empty or too long.")

    token, chat_id = _configuration(require_chat_id=True)
    _telegram_request(
        token,
        "sendMessage",
        {"chat_id": chat_id, "text": message},
    )


def send_test_notification() -> None:
    send_telegram_message(
        "🧪 SMART TRANSFORMER TELEGRAM TEST\n\n"
        "Status: TEST\n\n"
        "The Telegram alert connection is working."
    )


def _validate_finite_number(value: float, label: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{label} must be a finite number.")
    return float(value)


def classify_temperature(
    temperature: float,
    warning_max: float = TEMPERATURE_WARNING_C,
    critical_max: float = TEMPERATURE_CRITICAL_C,
) -> str:
    value = _validate_finite_number(temperature, "Temperature")
    if value > critical_max:
        return "critical"
    if value > warning_max:
        return "warning"
    return "normal"


def classify_voltage(
    voltage: float,
    warning_min: float = VOLTAGE_WARNING_MIN,
    warning_max: float = VOLTAGE_WARNING_MAX,
    critical_min: float = VOLTAGE_CRITICAL_MIN,
    critical_max: float = VOLTAGE_CRITICAL_MAX,
) -> str:
    value = _validate_finite_number(voltage, "Voltage")
    if value < critical_min or value > critical_max:
        return "critical"
    if value < warning_min or value > warning_max:
        return "warning"
    return "normal"


def classify_current(
    current: float,
    warning_max: float = CURRENT_WARNING_MAX,
    critical_max: float = CURRENT_CRITICAL_MAX,
) -> str:
    value = _validate_finite_number(current, "Current")
    if value > critical_max:
        return "critical"
    if value > warning_max:
        return "warning"
    return "normal"


def _temperature_message(status: str, temperature: float) -> str:
    if status == "warning":
        return (
            "⚠️ TRANSFORMER TEMPERATURE WARNING\n\n"
            f"Temperature: {temperature:.2f}°C\n"
            "Status: WARNING\n\n"
            "Please inspect the transformer monitoring system."
        )
    if status == "critical":
        return (
            "🚨 CRITICAL TRANSFORMER FAULT\n\n"
            f"Temperature: {temperature:.2f}°C\n"
            "Status: CRITICAL\n\n"
            "Immediate inspection required!"
        )
    if status == "normal":
        return (
            "✅ TRANSFORMER TEMPERATURE RECOVERED\n\n"
            f"Temperature: {temperature:.2f}°C\n"
            "Status: NORMAL\n\n"
            "Temperature has returned to the normal range."
        )
    raise ValueError("Unknown temperature alert status.")


def _voltage_message(status: str, voltage: float, fault_direction: str | None) -> str:
    label = "Undervoltage" if fault_direction == "undervoltage" else "Overvoltage"
    if status == "warning":
        return (
            f"⚠️ TRANSFORMER VOLTAGE WARNING ({label.upper()})\n\n"
            f"Voltage: {voltage:.2f} V\n"
            "Status: WARNING\n\n"
            "Please inspect the transformer monitoring system."
        )
    if status == "critical":
        return (
            f"🚨 CRITICAL TRANSFORMER VOLTAGE FAULT ({label.upper()})\n\n"
            f"Voltage: {voltage:.2f} V\n"
            "Status: CRITICAL\n\n"
            "Immediate inspection required!"
        )
    if status == "normal":
        return (
            "✅ TRANSFORMER VOLTAGE RECOVERED\n\n"
            f"Voltage: {voltage:.2f} V\n"
            "Status: NORMAL\n\n"
            "Voltage has returned to the normal range."
        )
    raise ValueError("Unknown voltage alert status.")


def _current_message(status: str, current: float) -> str:
    if status == "warning":
        return (
            "⚠️ TRANSFORMER CURRENT WARNING\n\n"
            f"Current: {current:.2f} A\n"
            "Status: WARNING\n\n"
            "Please inspect the transformer monitoring system."
        )
    if status == "critical":
        return (
            "🚨 CRITICAL TRANSFORMER CURRENT FAULT\n\n"
            f"Current: {current:.2f} A\n"
            "Status: CRITICAL\n\n"
            "Immediate inspection required!"
        )
    if status == "normal":
        return (
            "✅ TRANSFORMER CURRENT RECOVERED\n\n"
            f"Current: {current:.2f} A\n"
            "Status: NORMAL\n\n"
            "Current has returned to the normal range."
        )
    raise ValueError("Unknown current alert status.")


def _fault_event_message(event: dict) -> str:
    return (
        "🔔 NEW TRANSFORMER FAULT EVENT\n\n"
        f"Fault type: {event['fault_type']}\n"
        f"Severity: {event['severity']}\n"
        f"Status: {event.get('review_status', 'pending').upper()}\n"
        f"Start: {event['start_time']}\n"
        f"End: {event['end_time']}"
    )


class TelegramAlertManager:
    def __init__(self, thresholds: dict | None = None) -> None:
        self._lock = threading.Lock()
        self._thresholds = deepcopy(DEFAULT_THRESHOLDS)
        if thresholds is not None:
            self._apply_thresholds_unlocked(thresholds)
        self._last_temperature_status: str | None = None
        self._last_voltage_state: tuple[str, str | None] | None = None
        self._last_current_status: str | None = None
        self._pending_messages: deque[str] = deque()
        self._is_delivering = False

    def _apply_thresholds_unlocked(self, thresholds: dict) -> None:
        for sensor in ("voltage", "current", "temperature"):
            if sensor in thresholds and isinstance(thresholds[sensor], dict):
                self._thresholds[sensor].update(
                    {k: float(v) for k, v in thresholds[sensor].items()}
                )

    def get_thresholds(self) -> dict:
        with self._lock:
            return deepcopy(self._thresholds)

    def update_thresholds(self, thresholds: dict) -> dict:
        with self._lock:
            self._apply_thresholds_unlocked(thresholds)
            return deepcopy(self._thresholds)

    def observe_temperature(self, temperature: float) -> bool:
        with self._lock:
            limits = self._thresholds["temperature"]
            status = classify_temperature(
                temperature,
                warning_max=limits["warningMax"],
                critical_max=limits["criticalMax"],
            )
            previous_status = self._last_temperature_status
            self._last_temperature_status = status
            if status == previous_status:
                return False
            if previous_status is None and status == "normal":
                return False
            self._pending_messages.append(_temperature_message(status, temperature))
            return True

    def observe_voltage(self, voltage: float) -> bool:
        with self._lock:
            limits = self._thresholds["voltage"]
            status = classify_voltage(
                voltage,
                warning_min=limits["warningMin"],
                warning_max=limits["warningMax"],
                critical_min=limits["criticalMin"],
                critical_max=limits["criticalMax"],
            )
            direction = None
            if status != "normal":
                direction = "undervoltage" if voltage < limits["warningMin"] else "overvoltage"
            state = (status, direction)
            previous_state = self._last_voltage_state
            self._last_voltage_state = state
            if state == previous_state:
                return False
            if previous_state is None and status == "normal":
                return False
            self._pending_messages.append(_voltage_message(status, voltage, direction))
            return True

    def observe_current(self, current: float) -> bool:
        with self._lock:
            limits = self._thresholds["current"]
            status = classify_current(
                current,
                warning_max=limits["warningMax"],
                critical_max=limits["criticalMax"],
            )
            previous_status = self._last_current_status
            self._last_current_status = status
            if status == previous_status:
                return False
            if previous_status is None and status == "normal":
                return False
            self._pending_messages.append(_current_message(status, current))
            return True

    def enqueue_fault_event(self, event: dict) -> None:
        message = _fault_event_message(event)
        with self._lock:
            self._pending_messages.append(message)

    def deliver_pending(self) -> int:
        with self._lock:
            if self._is_delivering:
                return 0
            self._is_delivering = True

        delivered = 0
        while True:
            with self._lock:
                if not self._pending_messages:
                    self._is_delivering = False
                    return delivered
                message = self._pending_messages[0]

            try:
                send_telegram_message(message)
            except TelegramAlertError:
                with self._lock:
                    self._is_delivering = False
                logger.warning(
                    "Telegram alert delivery failed; the alert remains queued."
                )
                return delivered
            except Exception:
                with self._lock:
                    self._is_delivering = False
                raise

            with self._lock:
                self._pending_messages.popleft()
            delivered += 1


telegram_alert_manager = TelegramAlertManager()
