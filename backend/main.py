import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from supabase import create_client
from backend.telegram_alert import (
    TelegramAlertError,
    check_telegram_connection,
    send_test_notification,
    telegram_alert_manager,
)

logger = logging.getLogger("uvicorn.error")
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
load_dotenv(BACKEND_DIR / ".env")


def required_setting(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set.")
    return value


def normalize_supabase_url(url: str) -> str:
    normalized_url = url.rstrip("/")
    rest_api_suffix = "/rest/v1"
    if normalized_url.endswith(rest_api_suffix):
        return normalized_url[: -len(rest_api_suffix)]
    return normalized_url


supabase_url = normalize_supabase_url(required_setting("SUPABASE_URL"))
supabase_secret_key = required_setting("SUPABASE_SECRET_KEY")


def normalize_https_origin(value: str) -> str | None:
    if not value or value != value.strip():
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None

    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return None

    hostname = parsed.hostname.lower()
    if ":" in hostname:
        hostname = f"[{hostname}]"
    if port is not None and port != 443:
        hostname = f"{hostname}:{port}"
    return f"https://{hostname}"


def parse_operator_allowed_origins() -> tuple[str, ...]:
    configured = os.getenv("FAULT_OPERATOR_ALLOWED_ORIGINS", "").strip()
    if not configured:
        return ()

    origins = []
    for candidate in configured.split(","):
        origin = normalize_https_origin(candidate.strip())
        if origin is None:
            raise RuntimeError(
                "FAULT_OPERATOR_ALLOWED_ORIGINS must contain HTTPS origins."
            )
        if origin not in origins:
            origins.append(origin)
    return tuple(origins)


OPERATOR_ALLOWED_ORIGINS = parse_operator_allowed_origins()

try:
    supabase = create_client(supabase_url, supabase_secret_key)
except Exception as error:
    logger.exception("Could not initialize the Supabase client.")
    raise RuntimeError("Could not initialize the Supabase client.") from error

app = FastAPI(
    title="Smart Transformer Monitoring API",
    version="1.0.0",
)

# Keep legacy non-credentialed CORS when no browser origin is configured.
cors_origins = list(OPERATOR_ALLOWED_ORIGINS) or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=bool(OPERATOR_ALLOWED_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
)


class SensorData(BaseModel):
    temperature: float
    voltage: float
    current: float


SETTINGS_DB_PATH = BACKEND_DIR / "sensor_data.sqlite3"
_settings_lock = threading.Lock()
_DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,32}$")

DEFAULT_APP_SETTINGS = {
    "thresholds": {
        "voltage": {
            "warningMin": 11.4,
            "warningMax": 12.6,
            "criticalMin": 10.8,
            "criticalMax": 13.2,
        },
        "current": {"warningMax": 5.0, "criticalMax": 8.0},
        "temperature": {"warningMax": 50.0, "criticalMax": 65.0},
    },
    "preferences": {"temperatureUnit": "C"},
    "alerts": {
        "voltage": True,
        "current": True,
        "temperature": True,
        "warningNotifications": True,
    },
    "device": {
        "name": "ESP32 sensor gateway",
        "id": "ESP32-SENSOR-01",
    },
}


def _require_finite_in_range(
    value: float, label: str, minimum: float, maximum: float
) -> float:
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number.")
    if value < minimum or value > maximum:
        raise ValueError(f"{label} must be between {minimum} and {maximum}.")
    return float(value)


class VoltageThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warningMin: float
    warningMax: float
    criticalMin: float
    criticalMax: float

    @field_validator("warningMin", "warningMax", "criticalMin", "criticalMax")
    @classmethod
    def check_voltage_range(cls, value: float, info) -> float:
        return _require_finite_in_range(value, info.field_name, 0.0, 30.0)

    @model_validator(mode="after")
    def check_voltage_order(self):
        if not (
            self.criticalMin
            < self.warningMin
            < self.warningMax
            < self.criticalMax
        ):
            raise ValueError(
                "Voltage critical limits must surround the warning range."
            )
        return self


class CurrentThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warningMax: float
    criticalMax: float

    @field_validator("warningMax", "criticalMax")
    @classmethod
    def check_current_range(cls, value: float, info) -> float:
        return _require_finite_in_range(value, info.field_name, 0.0, 100.0)

    @model_validator(mode="after")
    def check_current_order(self):
        if self.warningMax >= self.criticalMax:
            raise ValueError(
                "The current critical limit must exceed its warning limit."
            )
        return self


class TemperatureThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warningMax: float
    criticalMax: float

    @field_validator("warningMax", "criticalMax")
    @classmethod
    def check_temperature_range(cls, value: float, info) -> float:
        return _require_finite_in_range(value, info.field_name, -40.0, 150.0)

    @model_validator(mode="after")
    def check_temperature_order(self):
        if self.warningMax >= self.criticalMax:
            raise ValueError(
                "The temperature critical limit must exceed its warning limit."
            )
        return self


class SensorThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voltage: VoltageThresholds
    current: CurrentThresholds
    temperature: TemperatureThresholds


class PreferencesSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperatureUnit: Literal["C", "F"] = "C"


class AlertPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voltage: bool = True
    current: bool = True
    temperature: bool = True
    warningNotifications: bool = True


class DeviceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = DEFAULT_APP_SETTINGS["device"]["name"]
    id: str = DEFAULT_APP_SETTINGS["device"]["id"]

    @field_validator("name")
    @classmethod
    def check_device_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not 2 <= len(trimmed) <= 40:
            raise ValueError("Device name must be between 2 and 40 characters.")
        return trimmed

    @field_validator("id")
    @classmethod
    def check_device_id(cls, value: str) -> str:
        trimmed = value.strip()
        if not _DEVICE_ID_PATTERN.fullmatch(trimmed):
            raise ValueError(
                "Device ID must be 3-32 characters using letters, numbers, "
                "dots, underscores or hyphens."
            )
        return trimmed


class SettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thresholds: SensorThresholds
    preferences: PreferencesSettings = Field(default_factory=PreferencesSettings)
    alerts: AlertPreferences = Field(default_factory=AlertPreferences)
    device: DeviceSettings = Field(default_factory=DeviceSettings)


def _load_persisted_settings() -> tuple[dict, bool]:
    with _settings_lock:
        if not SETTINGS_DB_PATH.exists():
            return deepcopy(DEFAULT_APP_SETTINGS), False
        try:
            with closing(sqlite3.connect(SETTINGS_DB_PATH)) as connection:
                row = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='app_settings'"
                ).fetchone()
                if row is None:
                    return deepcopy(DEFAULT_APP_SETTINGS), False
                stored = connection.execute(
                    "SELECT settings_json FROM app_settings WHERE id = 1"
                ).fetchone()
                if stored is None:
                    return deepcopy(DEFAULT_APP_SETTINGS), False
                parsed = json.loads(stored[0])
                validated = SettingsPayload.model_validate(parsed).model_dump()
                return validated, True
        except Exception as error:
            logger.warning(
                "Could not load persisted settings; falling back to defaults: %s",
                error,
            )
            return deepcopy(DEFAULT_APP_SETTINGS), False


def _save_persisted_settings(settings_dict: dict) -> None:
    payload = json.dumps(settings_dict, ensure_ascii=False)
    updated_at = datetime.now(timezone.utc).isoformat()
    with _settings_lock:
        SETTINGS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(SETTINGS_DB_PATH)) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    settings_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO app_settings (id, settings_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    settings_json = excluded.settings_json,
                    updated_at = excluded.updated_at
                """,
                (payload, updated_at),
            )
            connection.commit()


_initial_settings, _ = _load_persisted_settings()
telegram_alert_manager.update_thresholds(_initial_settings["thresholds"])


FaultType = Literal[
    "normal",
    "undervoltage",
    "overvoltage",
    "overcurrent",
    "overtemperature",
    "sensor_fault",
]
FaultSeverity = Literal["Low", "Medium", "High", "Critical"]
FaultReviewStatus = Literal["pending", "verified", "rejected"]


class FaultEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fault_type: FaultType
    severity: FaultSeverity
    start_time: datetime
    end_time: datetime
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("start_time", "end_time")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamps must include a timezone.")
        return value

    @model_validator(mode="after")
    def validate_event_interval(self):
        if self.end_time is not None and self.end_time <= self.start_time:
            raise ValueError("end_time must be later than start_time.")
        if self.fault_type == "normal" and self.severity != "Low":
            raise ValueError("Normal intervals must use Low severity.")
        return self


class FaultEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=1000)

    @field_validator("kind", "description")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Evidence fields must not be blank.")
        return value.strip()


class FaultVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)
    evidence: list[FaultEvidenceItem] = Field(min_length=1, max_length=20)

    @field_validator("reason")
    @classmethod
    def reject_blank_reason(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A verification reason is required.")
        return value.strip()


class FaultRejectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def reject_blank_reason(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A rejection reason is required.")
        return value.strip()


OPERATOR_SESSION_COOKIE = "__Host-fault_session"
OPERATOR_SESSION_TTL_SECONDS = 1800
PASSWORD_HASH_SCHEME = "pbkdf2_sha256"
PASSWORD_HASH_MIN_ITERATIONS = 600_000
PASSWORD_HASH_MAX_ITERATIONS = 2_000_000
LOGIN_FAILURE_WINDOW_SECONDS = 900
LOGIN_FAILURE_LIMIT = 5


@dataclass
class OperatorSession:
    operator_id: str
    csrf_token: str
    expires_at: float


_operator_sessions: dict[str, OperatorSession] = {}
_login_attempts: dict[str, list[float]] = {}
_operator_state_lock = threading.Lock()
fault_operator_bearer = HTTPBearer(auto_error=False)


def _session_key(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def _lookup_operator_session(session_id: str | None) -> OperatorSession | None:
    if not session_id:
        return None

    key = _session_key(session_id)
    with _operator_state_lock:
        session = _operator_sessions.get(key)
        if session is not None and session.expires_at <= time.monotonic():
            del _operator_sessions[key]
            return None
        return session


def _create_operator_session(operator_id: str) -> tuple[str, OperatorSession]:
    session_id = secrets.token_urlsafe(32)
    now = time.monotonic()
    session = OperatorSession(
        operator_id=operator_id,
        csrf_token=secrets.token_urlsafe(32),
        expires_at=now + OPERATOR_SESSION_TTL_SECONDS,
    )
    with _operator_state_lock:
        expired_sessions = [
            key
            for key, current in _operator_sessions.items()
            if current.expires_at <= now
        ]
        for key in expired_sessions:
            del _operator_sessions[key]
        _operator_sessions[_session_key(session_id)] = session
    return session_id, session


def _revoke_operator_session(session_id: str | None) -> None:
    if not session_id:
        return
    with _operator_state_lock:
        _operator_sessions.pop(_session_key(session_id), None)


def _configured_password_hash() -> tuple[int, bytes, bytes] | None:
    encoded = os.getenv("FAULT_OPERATOR_PASSWORD_HASH", "").strip()
    parts = encoded.split("$")
    if len(parts) != 4 or parts[0] != PASSWORD_HASH_SCHEME:
        return None

    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected_digest = bytes.fromhex(parts[3])
    except ValueError:
        return None

    if (
        not PASSWORD_HASH_MIN_ITERATIONS <= iterations <= PASSWORD_HASH_MAX_ITERATIONS
        or len(salt) < 16
        or len(expected_digest) != hashlib.sha256().digest_size
    ):
        return None
    return iterations, salt, expected_digest


def _password_matches(
    password: str,
    password_hash: tuple[int, bytes, bytes],
) -> bool:
    iterations, salt, expected_digest = password_hash
    actual_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
        dklen=len(expected_digest),
    )
    return hmac.compare_digest(actual_digest, expected_digest)


def _reserve_login_attempt(client_id: str) -> bool:
    now = time.monotonic()
    with _operator_state_lock:
        attempts = [
            timestamp
            for timestamp in _login_attempts.get(client_id, [])
            if now - timestamp < LOGIN_FAILURE_WINDOW_SECONDS
        ]
        if len(attempts) >= LOGIN_FAILURE_LIMIT:
            _login_attempts[client_id] = attempts
            return False
        attempts.append(now)
        _login_attempts[client_id] = attempts
        return True


def _clear_login_attempts(client_id: str) -> None:
    with _operator_state_lock:
        _login_attempts.pop(client_id, None)


def _validate_operator_origin(request: Request) -> None:
    if request.url.scheme.lower() != "https":
        raise HTTPException(
            status_code=403,
            detail="Operator sessions require HTTPS.",
        )

    origin = normalize_https_origin(request.headers.get("origin", ""))
    if not OPERATOR_ALLOWED_ORIGINS:
        raise HTTPException(
            status_code=503,
            detail="Operator session authentication is not configured.",
        )
    if origin is None or origin not in OPERATOR_ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")


def _require_operator_session(request: Request) -> OperatorSession:
    if request.url.scheme.lower() != "https":
        raise HTTPException(
            status_code=403,
            detail="Operator sessions require HTTPS.",
        )
    session = _lookup_operator_session(
        request.cookies.get(OPERATOR_SESSION_COOKIE)
    )
    if session is None:
        raise HTTPException(
            status_code=401,
            detail="A valid operator session is required.",
        )
    return session


def _require_session_csrf(request: Request, session: OperatorSession) -> None:
    _validate_operator_origin(request)
    supplied_token = request.headers.get("x-csrf-token", "")
    if not supplied_token or not hmac.compare_digest(
        supplied_token.encode("utf-8"),
        session.csrf_token.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=403,
            detail="A valid CSRF token is required.",
        )


def require_fault_operator(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(fault_operator_bearer),
    ],
) -> str:
    configured_operator_id = os.getenv("FAULT_OPERATOR_ID", "").strip()
    authorization_header = request.headers.get("authorization")

    if authorization_header is not None:
        configured_token = os.getenv("FAULT_OPERATOR_TOKEN", "").strip()
        if len(configured_token) < 32 or not configured_operator_id:
            raise HTTPException(
                status_code=503,
                detail="Fault-event operator authentication is not configured.",
            )
        if (
            credentials is None
            or credentials.scheme.lower() != "bearer"
            or not hmac.compare_digest(
                credentials.credentials.encode("utf-8"),
                configured_token.encode("utf-8"),
            )
        ):
            raise HTTPException(
                status_code=401,
                detail="A valid operator bearer token is required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return configured_operator_id

    if not configured_operator_id:
        raise HTTPException(
            status_code=503,
            detail="Fault-event operator authentication is not configured.",
        )

    session = _require_operator_session(request)
    if session.operator_id != configured_operator_id:
        _revoke_operator_session(
            request.cookies.get(OPERATOR_SESSION_COOKIE)
        )
        raise HTTPException(
            status_code=401,
            detail="A valid operator session is required.",
        )
    if request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        _require_session_csrf(request, session)
    return session.operator_id


async def login_operator(request: Request, response: Response) -> dict:
    _validate_operator_origin(request)
    operator_id = os.getenv("FAULT_OPERATOR_ID", "").strip()
    password_hash = _configured_password_hash()
    if not operator_id or password_hash is None:
        raise HTTPException(
            status_code=503,
            detail="Operator login is not configured.",
        )

    client_id = request.client.host if request.client else "unknown"
    if not _reserve_login_attempt(client_id):
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again later.",
            headers={"Retry-After": str(LOGIN_FAILURE_WINDOW_SECONDS)},
        )

    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid login request.") from error
    password = payload.get("password") if isinstance(payload, dict) else None
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise HTTPException(status_code=401, detail="Invalid operator credentials.")

    if not _password_matches(password, password_hash):
        raise HTTPException(status_code=401, detail="Invalid operator credentials.")

    _clear_login_attempts(client_id)
    _revoke_operator_session(request.cookies.get(OPERATOR_SESSION_COOKIE))
    session_id, session = _create_operator_session(operator_id)
    response.set_cookie(
        key=OPERATOR_SESSION_COOKIE,
        value=session_id,
        max_age=OPERATOR_SESSION_TTL_SECONDS,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": "authenticated",
        "operator_id": session.operator_id,
        "csrf_token": session.csrf_token,
    }


@app.post("/api/operator/login")
async def operator_login(request: Request, response: Response) -> dict:
    return await login_operator(request, response)


@app.get("/api/operator/session")
def operator_session_status(request: Request, response: Response) -> dict:
    session = _require_operator_session(request)
    operator_id = os.getenv("FAULT_OPERATOR_ID", "").strip()
    if not operator_id or session.operator_id != operator_id:
        _revoke_operator_session(request.cookies.get(OPERATOR_SESSION_COOKIE))
        raise HTTPException(
            status_code=401,
            detail="A valid operator session is required.",
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": "authenticated",
        "operator_id": session.operator_id,
        "csrf_token": session.csrf_token,
    }


@app.post("/api/operator/logout")
def operator_logout(request: Request, response: Response) -> dict:
    session = _require_operator_session(request)
    _require_session_csrf(request, session)
    _revoke_operator_session(request.cookies.get(OPERATOR_SESSION_COOKIE))
    response.delete_cookie(
        key=OPERATOR_SESSION_COOKIE,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "success"}


def parse_database_timestamp(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Database timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def format_fault_event(record: dict) -> dict:
    return {
        "id": record["id"],
        "fault_type": record["fault_type"],
        "severity": record["severity"],
        "start_time": record["start_time"],
        "end_time": record["end_time"],
        "verified": record["verified"],
        "review_status": record["review_status"],
        "reviewed_by": record["reviewed_by"],
        "reviewed_at": record["reviewed_at"],
        "verification_evidence": record["verification_evidence"],
        "rejection_reason": record["rejection_reason"],
        "notes": record["notes"],
        "created_at": record["created_at"],
    }


def get_fault_event(event_id: int) -> dict:
    try:
        result = (
            supabase.table("fault_events")
            .select("*")
            .eq("id", event_id)
            .limit(1)
            .execute()
        )
    except Exception as error:
        logger.exception("Failed to retrieve fault event %s from Supabase.", event_id)
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve the fault event.",
        ) from error
    if not result.data:
        raise HTTPException(status_code=404, detail="Fault event not found.")
    return result.data[0]


def has_actual_readings_in_interval(start_time: str, end_time: str) -> bool:
    try:
        result = (
            supabase.table("sensor_readings")
            .select("id", count="exact")
            .gte("created_at", start_time)
            .lt("created_at", end_time)
            .limit(1)
            .execute()
        )
    except Exception as error:
        logger.exception("Failed to associate sensor readings with a fault event.")
        raise HTTPException(
            status_code=503,
            detail="Unable to check sensor readings for this event.",
        ) from error
    return bool(result.data)


def verified_interval_conflicts(
    fault_type: str,
    start_time: datetime,
    end_time: datetime,
) -> bool:
    offset = 0
    page_size = 1000
    while True:
        try:
            result = (
                supabase.table("fault_events")
                .select("id,fault_type,start_time,end_time")
                .eq("review_status", "verified")
                .order("start_time")
                .order("id")
                .range(offset, offset + page_size - 1)
                .execute()
            )
        except Exception as error:
            logger.exception("Failed to check overlapping verified fault events.")
            raise HTTPException(
                status_code=503,
                detail="Unable to check for conflicting verified events.",
            ) from error

        page = result.data or []
        for existing in page:
            is_normal_conflict = (
                fault_type == "normal"
            ) != (existing["fault_type"] == "normal")
            if not is_normal_conflict:
                continue
            existing_start = parse_database_timestamp(existing["start_time"])
            existing_end = parse_database_timestamp(existing["end_time"])
            if start_time < existing_end and existing_start < end_time:
                return True

        if len(page) < page_size:
            return False
        offset += len(page)


def format_sensor_reading(record: dict) -> dict:
    return {
        "temperature": record["temperature"],
        "voltage": record["voltage"],
        "current": record["current"],
        "timestamp": record["created_at"],
    }


@app.get("/", include_in_schema=False)
def serve_frontend():
    index_file = PROJECT_ROOT / "index.html"
    if not index_file.is_file():
        raise HTTPException(
            status_code=404,
            detail="Frontend index.html was not found.",
        )
    return FileResponse(index_file)


@app.get("/health")
def read_health():
    return {"status": "healthy"}


@app.get("/api/settings")
def get_settings():
    settings, has_saved = _load_persisted_settings()
    return {
        "status": "success",
        "has_saved": has_saved,
        "data": settings,
    }


@app.put("/api/settings")
def update_settings(payload: SettingsPayload):
    saved = payload.model_dump()
    try:
        _save_persisted_settings(saved)
    except Exception as error:
        logger.exception("Failed to save settings to SQLite.")
        raise HTTPException(
            status_code=503,
            detail="Unable to persist settings.",
        ) from error

    telegram_alert_manager.update_thresholds(saved["thresholds"])
    logger.info(
        "Updated sensor thresholds: voltage=%s, current=%s, temperature=%s",
        saved["thresholds"]["voltage"],
        saved["thresholds"]["current"],
        saved["thresholds"]["temperature"],
    )
    return {
        "status": "success",
        "data": saved,
    }


@app.post("/api/sensor-data")
def receive_sensor_data(
    sensor_data: SensorData,
    background_tasks: BackgroundTasks,
):
    readings = sensor_data.model_dump()

    try:
        result = (
            supabase.table("sensor_readings")
            .insert(readings)
            .execute()
        )
        if not result.data:
            raise RuntimeError("Supabase did not return the inserted sensor reading.")
        saved_reading = format_sensor_reading(result.data[0])
    except Exception as error:
        logger.exception("Failed to insert sensor reading into Supabase.")
        raise HTTPException(
            status_code=503,
            detail="Unable to save sensor reading to the database.",
        ) from error

    logger.info(
        "Sensor reading inserted into Supabase: temperature=%s, voltage=%s, "
        "current=%s, timestamp=%s",
        saved_reading["temperature"],
        saved_reading["voltage"],
        saved_reading["current"],
        saved_reading["timestamp"],
    )
    should_deliver = telegram_alert_manager.observe_temperature(
        saved_reading["temperature"]
    )
    if telegram_alert_manager.observe_voltage(saved_reading["voltage"]):
        should_deliver = True
    if telegram_alert_manager.observe_current(saved_reading["current"]):
        should_deliver = True
    if should_deliver:
        background_tasks.add_task(telegram_alert_manager.deliver_pending)

    return {
        "message": "Sensor data received successfully",
        "status": "success",
        "data": saved_reading,
    }


@app.get("/api/sensor-data/latest")
def get_latest_sensor_data():
    try:
        result = (
            supabase.table("sensor_readings")
            .select("id,temperature,voltage,current,created_at")
            .order("created_at", desc=True)
            .order("id", desc=True)
            .limit(1)
            .execute()
        )
        latest_record = result.data[0] if result.data else None
        latest_reading = (
            {"id": latest_record.get("id"), **format_sensor_reading(latest_record)}
            if latest_record
            else None
        )
    except Exception as error:
        logger.exception("Failed to retrieve the latest sensor reading from Supabase.")
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve the latest sensor reading.",
        ) from error

    if latest_reading is None:
        logger.info("No sensor readings are available in Supabase.")
        return {
            "status": "waiting",
            "message": "No sensor data received yet",
            "data": None,
        }

    logger.info(
        "Serving latest Supabase sensor reading: timestamp=%s",
        latest_reading["timestamp"],
    )
    return {
        "status": "success",
        "data": latest_reading,
    }


@app.get("/api/sensor-data/history")
def get_sensor_data_history(
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    start_time: datetime | None = None,
    end_time: datetime | None = None,
):
    for name, value in (("start_time", start_time), ("end_time", end_time)):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(
                status_code=422,
                detail=f"{name} must include a timezone.",
            )
    if start_time is not None and end_time is not None and start_time >= end_time:
        raise HTTPException(
            status_code=422,
            detail="end_time must be later than start_time.",
        )

    query = (
        supabase.table("sensor_readings")
        .select("id,temperature,voltage,current,created_at", count="exact")
        .order("created_at", desc=True)
        .order("id", desc=True)
    )
    if start_time is not None:
        query = query.gte(
            "created_at",
            start_time.astimezone(timezone.utc).isoformat(),
        )
    if end_time is not None:
        query = query.lt(
            "created_at",
            end_time.astimezone(timezone.utc).isoformat(),
        )

    try:
        result = query.range(offset, offset + limit - 1).execute()
        if not isinstance(result.count, int):
            raise RuntimeError("Supabase did not return the exact history count.")
        history = [
            {"id": record.get("id"), **format_sensor_reading(record)}
            for record in result.data or []
        ]
    except Exception as error:
        logger.exception("Failed to retrieve sensor history from Supabase.")
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve sensor reading history.",
        ) from error

    total_count = result.count
    has_more = offset + len(history) < total_count
    logger.info(
        "Serving Supabase sensor history page: offset=%s, rows=%s, total=%s.",
        offset,
        len(history),
        total_count,
    )
    return {
        "status": "success",
        "count": len(history),
        "total_count": total_count,
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "data": history,
    }


@app.get("/api/telegram/connection-test")
def telegram_connection_test(
    operator_id: str = Depends(require_fault_operator),
):
    try:
        bot = check_telegram_connection()
    except TelegramAlertError as error:
        logger.warning(
            "Telegram connection test failed for operator=%s: %s",
            operator_id,
            error,
        )
        raise HTTPException(
            status_code=503,
            detail="Telegram connection test failed.",
        ) from error

    return {
        "status": "success",
        "connected": True,
        "bot": bot,
    }


@app.post("/api/telegram/test")
def telegram_test_notification(
    operator_id: str = Depends(require_fault_operator),
):
    try:
        send_test_notification()
    except TelegramAlertError as error:
        logger.warning(
            "Telegram test notification failed for operator=%s: %s",
            operator_id,
            error,
        )
        raise HTTPException(
            status_code=503,
            detail="Telegram test notification failed.",
        ) from error

    logger.info(
        "Telegram test notification sent by operator=%s.",
        operator_id,
    )
    return {
        "status": "success",
        "message": "Telegram test notification sent.",
    }


@app.post("/api/fault-events", status_code=201)
def create_fault_event(
    event: FaultEventCreate,
    background_tasks: BackgroundTasks,
    operator_id: str = Depends(require_fault_operator),
):
    start_time = event.start_time.astimezone(timezone.utc).isoformat()
    end_time = event.end_time.astimezone(timezone.utc).isoformat()
    payload = {
        "fault_type": event.fault_type,
        "severity": event.severity,
        "start_time": start_time,
        "end_time": end_time,
        "verified": False,
        "review_status": "pending",
        "reviewed_by": None,
        "reviewed_at": None,
        "verification_evidence": None,
        "rejection_reason": None,
        "notes": event.notes.strip() if event.notes else None,
    }

    try:
        result = (
            supabase.table("fault_events")
            .insert(payload)
            .execute()
        )
        if not result.data:
            raise RuntimeError("Supabase did not return the inserted fault event.")
        created_event = result.data[0]
    except Exception as error:
        logger.exception("Failed to create a pending fault event.")
        raise HTTPException(
            status_code=503,
            detail="Unable to create the fault event.",
        ) from error

    logger.info(
        "Created pending fault event id=%s by operator=%s.",
        created_event["id"],
        operator_id,
    )
    telegram_alert_manager.enqueue_fault_event(created_event)
    background_tasks.add_task(telegram_alert_manager.deliver_pending)

    return {
        "status": "success",
        "data": format_fault_event(created_event),
    }


@app.get("/api/fault-events")
def list_fault_events(
    operator_id: str = Depends(require_fault_operator),
    fault_type: FaultType | None = None,
    review_status: FaultReviewStatus | None = None,
    start_after: datetime | None = None,
    start_before: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    if start_after is not None and (
        start_after.tzinfo is None or start_after.utcoffset() is None
    ):
        raise HTTPException(
            status_code=422,
            detail="start_after must include a timezone.",
        )
    if start_before is not None and (
        start_before.tzinfo is None or start_before.utcoffset() is None
    ):
        raise HTTPException(
            status_code=422,
            detail="start_before must include a timezone.",
        )
    if start_after is not None and start_before is not None:
        if start_after >= start_before:
            raise HTTPException(
                status_code=422,
                detail="start_before must be later than start_after.",
            )

    query = (
        supabase.table("fault_events")
        .select("*", count="exact")
        .order("start_time", desc=True)
        .order("id", desc=True)
    )
    if fault_type is not None:
        query = query.eq("fault_type", fault_type)
    if review_status is not None:
        query = query.eq("review_status", review_status)
    if start_after is not None:
        query = query.gte(
            "start_time",
            start_after.astimezone(timezone.utc).isoformat(),
        )
    if start_before is not None:
        query = query.lt(
            "start_time",
            start_before.astimezone(timezone.utc).isoformat(),
        )

    try:
        result = query.range(offset, offset + limit - 1).execute()
    except Exception as error:
        logger.exception("Failed to list fault events for operator=%s.", operator_id)
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve fault events.",
        ) from error

    return {
        "status": "success",
        "count": result.count if result.count is not None else len(result.data or []),
        "data": [format_fault_event(record) for record in result.data or []],
    }


@app.get("/api/fault-events/{event_id}/readings")
def get_fault_event_readings(
    event_id: int,
    operator_id: str = Depends(require_fault_operator),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    event = get_fault_event(event_id)
    start_time = parse_database_timestamp(event["start_time"])
    end_time = (
        parse_database_timestamp(event["end_time"])
        if event["end_time"] is not None
        else datetime.now(timezone.utc)
    )
    if end_time <= start_time:
        raise HTTPException(
            status_code=409,
            detail="The fault event has an invalid time interval.",
        )

    try:
        result = (
            supabase.table("sensor_readings")
            .select("id,temperature,voltage,current,created_at", count="exact")
            .gte("created_at", start_time.isoformat())
            .lt("created_at", end_time.isoformat())
            .order("created_at")
            .order("id")
            .range(offset, offset + limit - 1)
            .execute()
        )
    except Exception as error:
        logger.exception(
            "Failed to retrieve readings for fault event id=%s.", event_id
        )
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve readings for the fault event.",
        ) from error

    logger.info(
        "Retrieved %s sensor readings for fault event id=%s by operator=%s.",
        len(result.data or []),
        event_id,
        operator_id,
    )
    return {
        "status": "success",
        "event_id": event_id,
        "interval": {
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "end_time_is_snapshot": event["end_time"] is None,
            "boundary_rule": "start_time <= created_at < end_time",
        },
        "count": result.count if result.count is not None else len(result.data or []),
        "data": result.data or [],
    }


@app.post("/api/fault-events/{event_id}/verify")
def verify_fault_event(
    event_id: int,
    review: FaultVerificationRequest,
    operator_id: str = Depends(require_fault_operator),
):
    verification_evidence = {
        "reason": review.reason,
        "items": [item.model_dump() for item in review.evidence],
    }
    try:
        result = supabase.rpc(
            "verify_fault_event_atomically",
            {
                "p_event_id": event_id,
                "p_reviewed_by": operator_id,
                "p_verification_evidence": verification_evidence,
            },
        ).execute()
    except Exception as error:
        logger.exception("Atomic verification RPC failed for event id=%s.", event_id)
        raise HTTPException(
            status_code=503,
            detail="Unable to verify the fault event.",
        ) from error

    outcome = result.data
    if not isinstance(outcome, dict) or not isinstance(outcome.get("status"), str):
        logger.error("Atomic verification RPC returned an invalid response.")
        raise HTTPException(
            status_code=503,
            detail="The verification service returned an invalid response.",
        )

    status = outcome["status"]
    if status == "verified":
        event_record = outcome.get("data")
        if not isinstance(event_record, dict):
            logger.error("Atomic verification RPC omitted the verified event.")
            raise HTTPException(
                status_code=503,
                detail="The verification service returned an invalid event.",
            )
        try:
            response_event = format_fault_event(event_record)
        except (KeyError, TypeError) as error:
            logger.exception(
                "Atomic verification RPC returned an incomplete event id=%s.",
                event_id,
            )
            raise HTTPException(
                status_code=503,
                detail="The verification service returned an invalid event.",
            ) from error

        logger.info(
            "Verified fault event id=%s by operator=%s.",
            event_id,
            operator_id,
        )
        return {
            "status": "success",
            "data": response_event,
        }

    status_responses = {
        "not_found": (404, "Fault event not found."),
        "not_pending": (409, "Only pending fault events can be verified."),
        "invalid_interval": (409, "The fault event has an invalid time interval."),
        "no_sensor_readings": (
            409,
            "No sensor readings exist in this event interval.",
        ),
        "overlap_conflict": (
            409,
            "The interval overlaps a verified normal/fault event.",
        ),
        "invalid_reviewer": (422, "A reviewer identity is required."),
        "invalid_evidence": (422, "Verification evidence is invalid."),
    }
    if status not in status_responses:
        logger.error("Atomic verification RPC returned unknown status=%s.", status)
        raise HTTPException(
            status_code=503,
            detail="The verification service returned an unknown status.",
        )

    status_code, default_detail = status_responses[status]
    detail = outcome.get("message")
    if not isinstance(detail, str) or not detail:
        detail = default_detail
    raise HTTPException(status_code=status_code, detail=detail)


@app.post("/api/fault-events/{event_id}/reject")
def reject_fault_event(
    event_id: int,
    review: FaultRejectionRequest,
    operator_id: str = Depends(require_fault_operator),
):
    get_fault_event(event_id)
    update = {
        "verified": False,
        "review_status": "rejected",
        "reviewed_by": operator_id,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "verification_evidence": None,
        "rejection_reason": review.reason,
    }
    try:
        result = (
            supabase.table("fault_events")
            .update(update)
            .eq("id", event_id)
            .eq("review_status", "pending")
            .select("*")
            .execute()
        )
    except Exception as error:
        logger.exception("Failed to reject fault event id=%s.", event_id)
        raise HTTPException(
            status_code=503,
            detail="Unable to reject the fault event.",
        ) from error

    if not result.data:
        raise HTTPException(
            status_code=409,
            detail="Only pending fault events can be rejected.",
        )

    logger.info(
        "Rejected fault event id=%s by operator=%s.",
        event_id,
        operator_id,
    )
    return {
        "status": "success",
        "data": format_fault_event(result.data[0]),
    }

# Serve frontend asset folders from the same Render service.
for folder in ("assets", "components", "css", "js"):
    folder_path = PROJECT_ROOT / folder
    if folder_path.is_dir():
        app.mount(
            f"/{folder}",
            StaticFiles(directory=str(folder_path)),
            name=folder,
        )
