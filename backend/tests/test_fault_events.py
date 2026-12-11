import hashlib
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from telegram_alert import TelegramAlertManager


OPERATOR_TOKEN = "test-only-operator-token-0123456789"
OPERATOR_ID = "test-operator"
OPERATOR_PASSWORD = "test-only-password-for-unit-tests"
PASSWORD_HASH_ITERATIONS = 600_000
PASSWORD_HASH_SALT = b"test-only-salt-123"
PASSWORD_HASH_DIGEST = hashlib.pbkdf2_hmac(
    "sha256",
    OPERATOR_PASSWORD.encode("utf-8"),
    PASSWORD_HASH_SALT,
    PASSWORD_HASH_ITERATIONS,
)
OPERATOR_PASSWORD_HASH = (
    f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}"
    f"${PASSWORD_HASH_SALT.hex()}${PASSWORD_HASH_DIGEST.hex()}"
)
OPERATOR_ORIGIN = "https://testserver"
AUTH_HEADERS = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
START_TIME = "2026-12-07T03:00:00+00:00"
END_TIME = "2026-12-07T03:03:00+00:00"


class FakeResponse:
    def __init__(self, data, count=None):
        self.data = data
        self.count = count


def parse_time(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc)


class FakeQuery:
    def __init__(self, database, table_name):
        self.database = database
        self.table_name = table_name
        self.operation = "select"
        self.payload = None
        self.filters = []
        self.orders = []
        self.start = None
        self.stop = None
        self.row_limit = None
        self.count_requested = False
        self.selected_columns = None

    def select(self, columns="*", count=None):
        self.selected_columns = columns
        self.count_requested = count == "exact"
        return self

    def insert(self, payload):
        self.operation = "insert"
        self.payload = deepcopy(payload)
        return self

    def update(self, payload):
        self.operation = "update"
        self.payload = deepcopy(payload)
        return self

    def eq(self, column, value):
        self.filters.append(("eq", column, value))
        return self

    def gte(self, column, value):
        self.filters.append(("gte", column, value))
        return self

    def lt(self, column, value):
        self.filters.append(("lt", column, value))
        return self

    def order(self, column, desc=False):
        self.orders.append((column, desc))
        return self

    def range(self, start, stop):
        self.start = start
        self.stop = stop
        return self

    def limit(self, value):
        self.row_limit = value
        return self

    def _matches(self, record):
        for operation, column, value in self.filters:
            record_value = record.get(column)
            if operation == "eq" and record_value != value:
                return False
            if operation == "gte" and parse_time(record_value) < parse_time(value):
                return False
            if operation == "lt" and parse_time(record_value) >= parse_time(value):
                return False
        return True

    def execute(self):
        self.database.query_count += 1
        records = self.database.tables.setdefault(self.table_name, [])

        if self.operation == "insert":
            inserted = deepcopy(self.payload)
            inserted["id"] = max((row["id"] for row in records), default=0) + 1
            inserted.setdefault(
                "created_at",
                datetime.now(timezone.utc).isoformat(),
            )
            records.append(inserted)
            return FakeResponse([deepcopy(inserted)])

        matching = [row for row in records if self._matches(row)]
        count = len(matching) if self.count_requested else None
        for column, descending in reversed(self.orders):
            matching.sort(key=lambda row: row[column], reverse=descending)

        if self.operation == "update":
            for record in matching:
                record.update(deepcopy(self.payload))
            return FakeResponse(deepcopy(matching), count)

        if self.start is not None:
            matching = matching[self.start : self.stop + 1]
        elif self.row_limit is not None:
            matching = matching[: self.row_limit]
        return FakeResponse(deepcopy(matching), count)


class FakeRpcQuery:
    def __init__(self, database, function_name, params):
        self.database = database
        self.function_name = function_name
        self.params = deepcopy(params)

    def execute(self):
        with self.database.rpc_lock:
            call_index = len(self.database.rpc_calls)
            self.database.rpc_calls.append(
                (self.function_name, deepcopy(self.params))
            )
            handler = self.database.rpc_handler
        if handler is None:
            raise AssertionError("A fake RPC response handler was not configured.")
        return FakeResponse(handler(self.function_name, self.params, call_index))


class FakeSupabase:
    def __init__(self):
        self.query_count = 0
        self.rpc_calls = []
        self.rpc_lock = Lock()
        self.rpc_handler = None
        self.tables = {
            "fault_events": [],
            "sensor_readings": [
                {
                    "id": 101,
                    "temperature": 28.5,
                    "voltage": 11.8,
                    "current": 0.6,
                    "created_at": "2026-12-07T03:01:00+00:00",
                },
                {
                    "id": 102,
                    "temperature": 28.6,
                    "voltage": 11.7,
                    "current": 0.7,
                    "created_at": "2026-12-07T03:02:00+00:00",
                },
                {
                    "id": 103,
                    "temperature": 28.6,
                    "voltage": 11.7,
                    "current": 0.7,
                    "created_at": END_TIME,
                },
            ],
        }

    def table(self, table_name):
        return FakeQuery(self, table_name)

    def rpc(self, function_name, params):
        return FakeRpcQuery(self, function_name, params)


class FaultEventApiTests(unittest.TestCase):
    def setUp(self):
        self.database = FakeSupabase()
        self.supabase_patch = patch.object(main, "supabase", self.database)
        self.supabase_patch.start()
        self.environment_patch = patch.dict(
            "os.environ",
            {
                "FAULT_OPERATOR_TOKEN": OPERATOR_TOKEN,
                "FAULT_OPERATOR_ID": OPERATOR_ID,
                "FAULT_OPERATOR_PASSWORD_HASH": OPERATOR_PASSWORD_HASH,
                "FAULT_OPERATOR_ALLOWED_ORIGINS": OPERATOR_ORIGIN,
            },
        )
        self.environment_patch.start()
        self.telegram_manager_patch = patch.object(
            main,
            "telegram_alert_manager",
            TelegramAlertManager(),
        )
        self.telegram_manager_patch.start()
        self.telegram_sender_patch = patch(
            "telegram_alert.send_telegram_message"
        )
        self.telegram_sender_patch.start()
        self.origin_patch = patch.object(
            main,
            "OPERATOR_ALLOWED_ORIGINS",
            (OPERATOR_ORIGIN,),
        )
        self.origin_patch.start()
        with main._operator_state_lock:
            main._operator_sessions.clear()
            main._login_attempts.clear()
        self.client = TestClient(main.app, base_url=OPERATOR_ORIGIN)

    def tearDown(self):
        self.client.close()
        self.origin_patch.stop()
        self.telegram_sender_patch.stop()
        self.telegram_manager_patch.stop()
        self.environment_patch.stop()
        self.supabase_patch.stop()

    def test_existing_root_and_health_routes_remain_available(self):
        root = self.client.get("/")
        health = self.client.get("/health")
        self.assertEqual(root.status_code, 200)
        self.assertEqual(root.json()["status"], "success")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "healthy")

    def create_event(self, **overrides):
        payload = {
            "fault_type": "undervoltage",
            "severity": "High",
            "start_time": START_TIME,
            "end_time": END_TIME,
            "notes": "Operator observation.",
        }
        payload.update(overrides)
        response = self.client.post(
            "/api/fault-events",
            json=payload,
            headers=AUTH_HEADERS,
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["data"]

    def login(self, password=OPERATOR_PASSWORD):
        return self.client.post(
            "/api/operator/login",
            json={"password": password},
            headers={"Origin": OPERATOR_ORIGIN},
        )

    def session_headers(self, csrf_token, origin=OPERATOR_ORIGIN):
        return {
            "Origin": origin,
            "X-CSRF-Token": csrf_token,
        }

    def verified_rpc_outcome(self, params):
        record = deepcopy(
            next(
                row
                for row in self.database.tables["fault_events"]
                if row["id"] == params["p_event_id"]
            )
        )
        record.update(
            {
                "verified": True,
                "review_status": "verified",
                "reviewed_by": params["p_reviewed_by"],
                "reviewed_at": datetime.now(timezone.utc).isoformat(),
                "verification_evidence": deepcopy(
                    params["p_verification_evidence"]
                ),
                "rejection_reason": None,
            }
        )
        return {"status": "verified", "data": record}

    def test_operator_authorization_is_required_before_database_access(self):
        response = self.client.get("/api/fault-events")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.database.query_count, 0)

        invalid = self.client.get(
            "/api/fault-events",
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertEqual(invalid.status_code, 401)
        self.assertEqual(self.database.query_count, 0)

    def test_missing_operator_configuration_fails_closed(self):
        with patch.dict(
            "os.environ",
            {"FAULT_OPERATOR_TOKEN": "", "FAULT_OPERATOR_ID": ""},
        ):
            response = self.client.get(
                "/api/fault-events",
                headers=AUTH_HEADERS,
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.database.query_count, 0)

    def test_operator_login_sets_secure_opaque_cookie_without_returning_secrets(self):
        response = self.login()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "authenticated")
        self.assertEqual(response.json()["operator_id"], OPERATOR_ID)
        self.assertTrue(response.json()["csrf_token"])

        cookie = response.headers["set-cookie"]
        self.assertIn(f"{main.OPERATOR_SESSION_COOKIE}=", cookie)
        self.assertIn("httponly", cookie.lower())
        self.assertIn("secure", cookie.lower())
        self.assertIn("samesite=strict", cookie.lower())
        self.assertIn("path=/", cookie.lower())
        self.assertNotIn("domain=", cookie.lower())
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(
            self.client.cookies.get(main.OPERATOR_SESSION_COOKIE),
            cookie.split(";", 1)[0].split("=", 1)[1],
        )
        self.assertNotIn(OPERATOR_TOKEN, response.text)
        self.assertNotIn(OPERATOR_PASSWORD, response.text)
        self.assertNotIn(OPERATOR_PASSWORD_HASH, response.text)

    def test_operator_login_rejects_bad_password_and_missing_hash_configuration(self):
        bad_password = "incorrect-test-password"
        invalid = self.login(password=bad_password)
        self.assertEqual(invalid.status_code, 401)
        self.assertNotIn(bad_password, invalid.text)
        self.assertNotIn(OPERATOR_TOKEN, invalid.text)

        with patch.dict(
            "os.environ",
            {"FAULT_OPERATOR_PASSWORD_HASH": ""},
        ):
            unconfigured = self.login()
        self.assertEqual(unconfigured.status_code, 503)
        self.assertNotIn(OPERATOR_PASSWORD_HASH, unconfigured.text)

    def test_operator_login_validates_origin_and_rate_limits_failures(self):
        disallowed = self.client.post(
            "/api/operator/login",
            json={"password": OPERATOR_PASSWORD},
            headers={"Origin": "https://attacker.example"},
        )
        self.assertEqual(disallowed.status_code, 403)

        with TestClient(main.app, base_url="http://testserver") as insecure_client:
            insecure = insecure_client.post(
                "/api/operator/login",
                json={"password": OPERATOR_PASSWORD},
                headers={"Origin": OPERATOR_ORIGIN},
            )
        self.assertEqual(insecure.status_code, 403)

        for _ in range(main.LOGIN_FAILURE_LIMIT):
            response = self.login(password="incorrect-test-password")
            self.assertEqual(response.status_code, 401)
        limited = self.login(password="incorrect-test-password")
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers["retry-after"], "900")
        self.assertNotIn(OPERATOR_PASSWORD, limited.text)

    def test_operator_session_status_and_logout(self):
        login = self.login()
        self.assertEqual(login.status_code, 200, login.text)
        csrf_token = login.json()["csrf_token"]

        status = self.client.get("/api/operator/session")
        self.assertEqual(status.status_code, 200, status.text)
        self.assertEqual(status.json()["operator_id"], OPERATOR_ID)
        self.assertEqual(status.json()["csrf_token"], csrf_token)
        self.assertEqual(status.headers["cache-control"], "no-store")

        logout = self.client.post(
            "/api/operator/logout",
            headers=self.session_headers(csrf_token),
        )
        self.assertEqual(logout.status_code, 200, logout.text)
        self.assertEqual(logout.json(), {"status": "success"})
        self.assertEqual(
            self.client.get("/api/operator/session").status_code,
            401,
        )
        self.assertIsNone(self.client.cookies.get(main.OPERATOR_SESSION_COOKIE))

    def test_expired_operator_session_is_rejected(self):
        login = self.login()
        self.assertEqual(login.status_code, 200, login.text)
        session_id = self.client.cookies.get(main.OPERATOR_SESSION_COOKIE)
        session_key = main._session_key(session_id)
        main._operator_sessions[session_key].expires_at = time.monotonic() - 1

        status = self.client.get("/api/operator/session")
        event_list = self.client.get("/api/fault-events")
        self.assertEqual(status.status_code, 401)
        self.assertEqual(event_list.status_code, 401)
        self.assertEqual(self.database.query_count, 0)

    def test_invalid_bearer_does_not_fall_back_to_valid_session_cookie(self):
        login = self.login()
        self.assertEqual(login.status_code, 200, login.text)

        response = self.client.get(
            "/api/fault-events",
            headers={"Authorization": "Bearer invalid-token"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.database.query_count, 0)

    def test_cookie_authenticates_all_fault_event_routes_and_uses_server_identity(self):
        login = self.login()
        self.assertEqual(login.status_code, 200, login.text)
        csrf_headers = self.session_headers(login.json()["csrf_token"])

        event_payload = {
            "fault_type": "undervoltage",
            "severity": "High",
            "start_time": START_TIME,
            "end_time": END_TIME,
            "notes": "Session-authenticated event.",
        }
        created = self.client.post(
            "/api/fault-events",
            json=event_payload,
            headers=csrf_headers,
        )
        self.assertEqual(created.status_code, 201, created.text)
        first_event = created.json()["data"]
        self.assertIsNone(first_event["reviewed_by"])

        listed = self.client.get("/api/fault-events")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["count"], 1)

        readings = self.client.get(
            f"/api/fault-events/{first_event['id']}/readings"
        )
        self.assertEqual(readings.status_code, 200, readings.text)
        self.assertEqual(readings.json()["count"], 2)

        self.database.rpc_handler = (
            lambda _function_name, params, _call_index:
            self.verified_rpc_outcome(params)
        )
        verified = self.client.post(
            f"/api/fault-events/{first_event['id']}/verify",
            json={
                "reason": "Confirmed by the authenticated operator.",
                "evidence": [
                    {"kind": "inspection", "description": "Checked safely."}
                ],
            },
            headers=csrf_headers,
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertEqual(verified.json()["data"]["reviewed_by"], OPERATOR_ID)

        rejected_event = self.client.post(
            "/api/fault-events",
            json=event_payload,
            headers=csrf_headers,
        )
        self.assertEqual(rejected_event.status_code, 201, rejected_event.text)
        rejected = self.client.post(
            f"/api/fault-events/{rejected_event.json()['data']['id']}/reject",
            json={"reason": "Evidence did not support this event."},
            headers=csrf_headers,
        )
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["data"]["reviewed_by"], OPERATOR_ID)

    def test_cookie_authenticated_mutations_require_csrf_and_allowed_origin(self):
        event = self.create_event()
        login = self.login()
        self.assertEqual(login.status_code, 200, login.text)

        event_payload = {
            "fault_type": "normal",
            "severity": "Low",
            "start_time": START_TIME,
            "end_time": END_TIME,
        }
        mutation_requests = [
            (
                "/api/fault-events",
                event_payload,
            ),
            (
                f"/api/fault-events/{event['id']}/verify",
                {
                    "reason": "Reviewed event.",
                    "evidence": [
                        {"kind": "record", "description": "Human confirmation."}
                    ],
                },
            ),
            (
                f"/api/fault-events/{event['id']}/reject",
                {"reason": "Rejected after review."},
            ),
        ]
        self.database.query_count = 0
        for path, payload in mutation_requests:
            with self.subTest(path=path):
                response = self.client.post(
                    path,
                    json=payload,
                    headers={"Origin": OPERATOR_ORIGIN},
                )
                self.assertEqual(response.status_code, 403)

        csrf_token = login.json()["csrf_token"]
        wrong_origin = self.client.post(
            "/api/fault-events",
            json=event_payload,
            headers=self.session_headers(
                csrf_token,
                origin="https://attacker.example",
            ),
        )
        self.assertEqual(wrong_origin.status_code, 403)
        logout_without_csrf = self.client.post(
            "/api/operator/logout",
            headers={"Origin": OPERATOR_ORIGIN},
        )
        self.assertEqual(logout_without_csrf.status_code, 403)
        self.assertEqual(self.database.query_count, 0)
        self.assertEqual(len(self.database.rpc_calls), 0)

    def test_sensor_data_apis_remain_unchanged_without_operator_session(self):
        inserted = self.client.post(
            "/api/sensor-data",
            json={"temperature": 31.2, "voltage": 12.1, "current": 0.8},
        )
        self.assertEqual(inserted.status_code, 200, inserted.text)
        self.assertEqual(inserted.json()["status"], "success")

        latest = self.client.get("/api/sensor-data/latest")
        self.assertEqual(latest.status_code, 200, latest.text)
        self.assertEqual(latest.json()["status"], "success")
        self.assertIsNotNone(latest.json()["data"]["id"])

        history = self.client.get("/api/sensor-data/history")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()["status"], "success")
        self.assertEqual(history.json()["count"], 4)

    def test_sensor_history_filters_time_range_and_paginates_without_truncating_count(self):
        params = {
            "start_time": "2026-12-07T03:01:00+00:00",
            "end_time": "2026-12-07T03:03:00+00:00",
            "limit": 1,
        }

        first_page = self.client.get("/api/sensor-data/history", params=params)
        second_page = self.client.get(
            "/api/sensor-data/history",
            params={**params, "offset": 1},
        )

        self.assertEqual(first_page.status_code, 200, first_page.text)
        self.assertEqual(first_page.json()["count"], 1)
        self.assertEqual(first_page.json()["total_count"], 2)
        self.assertTrue(first_page.json()["has_more"])
        self.assertEqual(first_page.json()["data"][0]["id"], 102)
        self.assertEqual(second_page.status_code, 200, second_page.text)
        self.assertFalse(second_page.json()["has_more"])
        self.assertEqual(second_page.json()["data"][0]["id"], 101)

    def test_sensor_history_preserves_same_timestamp_rows_and_nullable_fields(self):
        self.database.tables["sensor_readings"].extend(
            [
                {
                    "id": 104,
                    "temperature": None,
                    "voltage": 11.6,
                    "current": 0.9,
                    "created_at": "2026-12-07T03:02:00+00:00",
                },
                {
                    "id": 105,
                    "temperature": 28.7,
                    "voltage": 11.5,
                    "current": 1.0,
                    "created_at": "2026-12-07T03:02:00+00:00",
                },
            ]
        )

        response = self.client.get("/api/sensor-data/history")

        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()["data"]
        rows_at_same_time = [
            row for row in rows
            if row["timestamp"] == "2026-12-07T03:02:00+00:00"
        ]
        self.assertEqual({row["id"] for row in rows_at_same_time}, {102, 104, 105})
        nullable_row = next(row for row in rows if row["id"] == 104)
        self.assertIsNone(nullable_row["temperature"])

    def test_sensor_history_rejects_timezone_free_or_reversed_ranges(self):
        timezone_free = self.client.get(
            "/api/sensor-data/history",
            params={"start_time": "2026-12-07T03:01:00"},
        )
        reversed_range = self.client.get(
            "/api/sensor-data/history",
            params={
                "start_time": "2026-12-07T03:03:00+00:00",
                "end_time": "2026-12-07T03:01:00+00:00",
            },
        )

        self.assertEqual(timezone_free.status_code, 422)
        self.assertEqual(reversed_range.status_code, 422)

    def test_sensor_ingestion_schedules_telegram_only_after_insert(self):
        with (
            patch.object(
                main.telegram_alert_manager,
                "observe_temperature",
                return_value=True,
            ) as observe_temperature,
            patch.object(
                main.telegram_alert_manager,
                "deliver_pending",
            ) as deliver_pending,
        ):
            response = self.client.post(
                "/api/sensor-data",
                json={"temperature": 31.2, "voltage": 12.1, "current": 0.8},
            )

        self.assertEqual(response.status_code, 200, response.text)
        observe_temperature.assert_called_once_with(31.2)
        deliver_pending.assert_called_once_with()

    def test_fault_event_creation_schedules_telegram_notification(self):
        with (
            patch.object(
                main.telegram_alert_manager,
                "enqueue_fault_event",
            ) as enqueue_fault_event,
            patch.object(
                main.telegram_alert_manager,
                "deliver_pending",
            ) as deliver_pending,
        ):
            event = self.create_event()

        enqueue_fault_event.assert_called_once()
        self.assertEqual(
            enqueue_fault_event.call_args.args[0]["id"],
            event["id"],
        )
        deliver_pending.assert_called_once_with()

    def test_create_always_starts_pending_and_rejects_client_verified_field(self):
        forbidden = self.client.post(
            "/api/fault-events",
            json={
                "fault_type": "undervoltage",
                "severity": "High",
                "start_time": START_TIME,
                "end_time": END_TIME,
                "verified": True,
            },
            headers=AUTH_HEADERS,
        )
        self.assertEqual(forbidden.status_code, 422)

        event = self.create_event()
        self.assertEqual(event["review_status"], "pending")
        self.assertFalse(event["verified"])
        self.assertIsNone(event["reviewed_by"])
        self.assertEqual(event["fault_type"], "undervoltage")
        stored = self.database.tables["fault_events"][0]
        self.assertEqual(
            {
                field: stored[field]
                for field in (
                    "verified",
                    "review_status",
                    "reviewed_by",
                    "reviewed_at",
                    "verification_evidence",
                    "rejection_reason",
                )
            },
            {
                "verified": False,
                "review_status": "pending",
                "reviewed_by": None,
                "reviewed_at": None,
                "verification_evidence": None,
                "rejection_reason": None,
            },
        )

    def test_category_severity_and_timezone_validation(self):
        invalid_events = [
            {"fault_type": "threshold_crossing"},
            {"fault_type": "normal", "severity": "Medium"},
            {"start_time": "2026-12-07T03:00:00"},
            {"end_time": "2026-12-07T02:59:59+00:00"},
            {"end_time": None},
        ]
        for override in invalid_events:
            with self.subTest(override=override):
                payload = {
                    "fault_type": "normal",
                    "severity": "Low",
                    "start_time": START_TIME,
                    "end_time": END_TIME,
                }
                payload.update(override)
                response = self.client.post(
                    "/api/fault-events",
                    json=payload,
                    headers=AUTH_HEADERS,
                )
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.database.tables["fault_events"], [])

    def test_normal_interval_uses_low_severity_and_is_pending(self):
        event = self.create_event(fault_type="normal", severity="Low")
        self.assertEqual(event["fault_type"], "normal")
        self.assertEqual(event["severity"], "Low")
        self.assertEqual(event["review_status"], "pending")
        self.assertFalse(event["verified"])

    def test_verify_requires_human_reason_and_evidence_and_updates_status(self):
        event = self.create_event()

        def rpc_handler(_function_name, params, call_index):
            if call_index == 0:
                return self.verified_rpc_outcome(params)
            return {
                "status": "not_pending",
                "message": "Only pending events can be verified.",
            }

        self.database.rpc_handler = rpc_handler
        response = self.client.post(
            f"/api/fault-events/{event['id']}/verify",
            json={
                "reason": "Confirmed against an operator test record.",
                "evidence": [
                    {
                        "kind": "test_record",
                        "description": "Operator-reviewed test log.",
                    }
                ],
            },
            headers=AUTH_HEADERS,
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["data"]
        self.assertTrue(result["verified"])
        self.assertEqual(result["review_status"], "verified")
        self.assertEqual(result["reviewed_by"], OPERATOR_ID)
        self.assertEqual(
            result["verification_evidence"]["reason"],
            "Confirmed against an operator test record.",
        )
        self.assertIsNotNone(result["reviewed_at"])
        reviewed_at = datetime.fromisoformat(
            result["reviewed_at"].replace("Z", "+00:00")
        )
        self.assertIsNotNone(reviewed_at.utcoffset())
        self.assertEqual(
            self.database.rpc_calls[0],
            (
                "verify_fault_event_atomically",
                {
                    "p_event_id": event["id"],
                    "p_reviewed_by": OPERATOR_ID,
                    "p_verification_evidence": {
                        "reason": "Confirmed against an operator test record.",
                        "items": [
                            {
                                "kind": "test_record",
                                "description": "Operator-reviewed test log.",
                            }
                        ],
                    },
                },
            ),
        )

        repeated = self.client.post(
            f"/api/fault-events/{event['id']}/verify",
            json={
                "reason": "Repeated verification.",
                "evidence": [
                    {"kind": "record", "description": "Second attempt."}
                ],
            },
            headers=AUTH_HEADERS,
        )
        self.assertEqual(repeated.status_code, 409)

    def test_verification_rejects_intervals_without_sensor_rows(self):
        event = self.create_event(
            start_time="2026-12-07T04:00:00+00:00",
            end_time="2026-12-07T04:01:00+00:00",
        )
        self.database.query_count = 0
        self.database.rpc_handler = lambda *_: {
            "status": "no_sensor_readings",
            "message": "No sensor readings exist in this event interval.",
        }
        response = self.client.post(
            f"/api/fault-events/{event['id']}/verify",
            json={
                "reason": "Reviewed event.",
                "evidence": [
                    {"kind": "record", "description": "Human confirmation."}
                ],
            },
            headers=AUTH_HEADERS,
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.database.query_count, 0)
        self.assertEqual(len(self.database.rpc_calls), 1)

    def test_sensor_fault_can_be_verified_without_sensor_readings(self):
        event = self.create_event(fault_type="sensor_fault", severity="High")
        self.database.tables["sensor_readings"].clear()
        self.database.query_count = 0
        self.database.rpc_handler = (
            lambda _function_name, params, _call_index:
            self.verified_rpc_outcome(params)
        )

        response = self.client.post(
            f"/api/fault-events/{event['id']}/verify",
            json={
                "reason": "Sensor fault confirmed by an operator.",
                "evidence": [
                    {"kind": "inspection", "description": "Sensor inspection."}
                ],
            },
            headers=AUTH_HEADERS,
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.database.query_count, 0)
        self.assertEqual(len(self.database.rpc_calls), 1)

    def test_concurrent_overlapping_verifications_map_rpc_conflict_to_409(self):
        normal_event = self.create_event(
            fault_type="normal",
            severity="Low",
        )
        fault_event = self.create_event(
            fault_type="undervoltage",
            severity="High",
        )
        barrier = Barrier(2)

        def rpc_handler(_function_name, params, _call_index):
            barrier.wait(timeout=5)
            if params["p_event_id"] == normal_event["id"]:
                return self.verified_rpc_outcome(params)
            return {
                "status": "overlap_conflict",
                "message": "The interval overlaps a verified normal/fault event.",
            }

        self.database.rpc_handler = rpc_handler

        def verify(event_id):
            with TestClient(main.app) as client:
                return client.post(
                    f"/api/fault-events/{event_id}/verify",
                    json={
                        "reason": "Operator reviewed the interval.",
                        "evidence": [
                            {
                                "kind": "review",
                                "description": "Operator-reviewed evidence.",
                            }
                        ],
                    },
                    headers=AUTH_HEADERS,
                )

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(verify, [normal_event["id"], fault_event["id"]])
            )

        self.assertEqual(
            sorted(response.status_code for response in responses),
            [200, 409],
        )
        self.assertEqual(len(self.database.rpc_calls), 2)

    def test_concurrent_reviews_of_same_event_return_one_conflict(self):
        event = self.create_event()
        barrier = Barrier(2)

        def rpc_handler(_function_name, params, call_index):
            barrier.wait(timeout=5)
            if call_index == 0:
                return self.verified_rpc_outcome(params)
            return {
                "status": "not_pending",
                "message": "Only pending events can be verified.",
            }

        self.database.rpc_handler = rpc_handler

        def verify():
            with TestClient(main.app) as client:
                return client.post(
                    f"/api/fault-events/{event['id']}/verify",
                    json={
                        "reason": "Operator reviewed the event.",
                        "evidence": [
                            {
                                "kind": "review",
                                "description": "Operator-reviewed evidence.",
                            }
                        ],
                    },
                    headers=AUTH_HEADERS,
                )

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(lambda _: verify(), range(2)))

        self.assertEqual(
            sorted(response.status_code for response in responses),
            [200, 409],
        )
        self.assertEqual(len(self.database.rpc_calls), 2)

    def test_reject_keeps_verified_false_and_records_reviewer_and_reason(self):
        event = self.create_event()
        response = self.client.post(
            f"/api/fault-events/{event['id']}/reject",
            json={"reason": "Reference evidence did not support the event."},
            headers=AUTH_HEADERS,
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["data"]
        self.assertEqual(result["review_status"], "rejected")
        self.assertFalse(result["verified"])
        self.assertEqual(result["reviewed_by"], OPERATOR_ID)
        self.assertEqual(
            result["rejection_reason"],
            "Reference evidence did not support the event.",
        )
        stored = self.database.tables["fault_events"][0]
        self.assertEqual(
            {
                field: stored[field]
                for field in (
                    "verified",
                    "review_status",
                    "reviewed_by",
                    "reviewed_at",
                    "verification_evidence",
                    "rejection_reason",
                )
            },
            {
                "verified": False,
                "review_status": "rejected",
                "reviewed_by": OPERATOR_ID,
                "reviewed_at": stored["reviewed_at"],
                "verification_evidence": None,
                "rejection_reason": (
                    "Reference evidence did not support the event."
                ),
            },
        )
        reviewed_at = datetime.fromisoformat(
            stored["reviewed_at"].replace("Z", "+00:00")
        )
        self.assertIsNotNone(reviewed_at.utcoffset())

    def test_verify_rejects_missing_or_empty_evidence_and_blank_reasons(self):
        evidence = [{"kind": "record", "description": "Human confirmation."}]
        invalid_requests = [
            {"reason": "Reviewed event."},
            {"reason": "Reviewed event.", "evidence": []},
            {"reason": "Reviewed event.", "evidence": [{}]},
            {
                "reason": "Reviewed event.",
                "evidence": [{"kind": " ", "description": "Human confirmation."}],
            },
            {"reason": "", "evidence": evidence},
            {"reason": "   ", "evidence": evidence},
        ]
        for request in invalid_requests:
            with self.subTest(request=request):
                response = self.client.post(
                    "/api/fault-events/1/verify",
                    json=request,
                    headers=AUTH_HEADERS,
                )
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.database.query_count, 0)

    def test_readings_association_uses_start_inclusive_end_exclusive_interval(self):
        event = self.create_event()
        response = self.client.get(
            f"/api/fault-events/{event['id']}/readings",
            headers=AUTH_HEADERS,
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["count"], 2)
        self.assertEqual(
            [reading["id"] for reading in result["data"]],
            [101, 102],
        )
        self.assertEqual(
            result["interval"]["boundary_rule"],
            "start_time <= created_at < end_time",
        )

    def test_list_filters_review_status_and_pagination(self):
        self.create_event()
        response = self.client.get(
            "/api/fault-events?review_status=pending&limit=1&offset=0",
            headers=AUTH_HEADERS,
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["data"][0]["review_status"], "pending")


if __name__ == "__main__":
    unittest.main()
