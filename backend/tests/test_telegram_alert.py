import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from telegram_alert import (
    TelegramAlertError,
    TelegramAlertManager,
    check_telegram_connection,
    classify_current,
    classify_temperature,
    classify_voltage,
    send_telegram_message,
)

TEST_BOT_TOKEN = f"123456789:{'T' * 32}"
TEST_CHAT_ID = "-1001234567890"
TEST_OPERATOR_ID = "test-operator"
TEST_OPERATOR_TOKEN = "test-only-operator-token-0123456789"
TEST_OPERATOR_ORIGIN = "https://testserver"


class FakeTelegramResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, size=-1):
        return self.payload


class TelegramTemperatureAlertTests(unittest.TestCase):
    def test_temperature_threshold_boundaries(self):
        self.assertEqual(classify_temperature(30), "normal")
        self.assertEqual(classify_temperature(30.01), "warning")
        self.assertEqual(classify_temperature(40), "warning")
        self.assertEqual(classify_temperature(40.01), "critical")

    def test_alerts_are_queued_only_on_status_changes_and_include_recovery(self):
        manager = TelegramAlertManager()
        with patch("telegram_alert.send_telegram_message") as send_message:
            self.assertFalse(manager.observe_temperature(30))
            self.assertTrue(manager.observe_temperature(30.69))
            self.assertFalse(manager.observe_temperature(31.0))
            self.assertTrue(manager.observe_temperature(41.5))
            self.assertTrue(manager.observe_temperature(30))

            self.assertEqual(manager.deliver_pending(), 3)

        messages = [call.args[0] for call in send_message.call_args_list]
        self.assertEqual(len(messages), 3)
        self.assertIn("TRANSFORMER TEMPERATURE WARNING", messages[0])
        self.assertIn("Temperature: 30.69°C", messages[0])
        self.assertIn("CRITICAL TRANSFORMER FAULT", messages[1])
        self.assertIn("Temperature: 41.50°C", messages[1])
        self.assertIn("TEMPERATURE RECOVERED", messages[2])
        self.assertIn("Status: NORMAL", messages[2])

    def test_initial_normal_reading_does_not_send_recovery(self):
        manager = TelegramAlertManager()
        self.assertFalse(manager.observe_temperature(25))
        with patch("telegram_alert.send_telegram_message") as send_message:
            self.assertEqual(manager.deliver_pending(), 0)
        send_message.assert_not_called()

    def test_non_finite_temperature_is_rejected(self):
        with self.assertRaises(ValueError):
            classify_temperature(float("nan"))

    def test_missing_telegram_configuration_fails_before_network_request(self):
        with patch.dict(
            os.environ,
            {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""},
        ), patch("telegram_alert.urlopen") as urlopen:
            with self.assertRaises(TelegramAlertError):
                send_telegram_message("test")
        urlopen.assert_not_called()

    def test_network_errors_are_sanitized(self):
        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": TEST_BOT_TOKEN,
                "TELEGRAM_CHAT_ID": TEST_CHAT_ID,
            },
        ), patch(
            "telegram_alert.urlopen",
            side_effect=URLError("private transport detail"),
        ):
            with self.assertRaises(TelegramAlertError) as caught:
                send_telegram_message("test")

        self.assertNotIn(TEST_BOT_TOKEN, str(caught.exception))
        self.assertNotIn("private transport detail", str(caught.exception))

    def test_connection_check_returns_only_public_bot_metadata(self):
        with patch.dict(
            os.environ,
            {"TELEGRAM_BOT_TOKEN": TEST_BOT_TOKEN},
        ), patch(
            "telegram_alert.urlopen",
            return_value=FakeTelegramResponse(
                b'{"ok":true,"result":{"id":123,"is_bot":true,"username":"test_bot"}}'
            ),
        ):
            bot = check_telegram_connection()

        self.assertEqual(bot, {"id": 123, "is_bot": True, "username": "test_bot"})
        self.assertNotIn("token", bot)


class TelegramProtectedEndpointTests(unittest.TestCase):
    def setUp(self):
        self.environment_patch = patch.dict(
            os.environ,
            {
                "FAULT_OPERATOR_TOKEN": TEST_OPERATOR_TOKEN,
                "FAULT_OPERATOR_ID": TEST_OPERATOR_ID,
            },
        )
        self.environment_patch.start()
        self.client = TestClient(main.app, base_url=TEST_OPERATOR_ORIGIN)

    def tearDown(self):
        self.client.close()
        self.environment_patch.stop()

    def test_connection_test_requires_operator_authentication(self):
        with patch.object(
            main,
            "check_telegram_connection",
            return_value={"username": "test_bot"},
        ) as connection_check:
            unauthorized = self.client.get("/api/telegram/connection-test")
            authorized = self.client.get(
                "/api/telegram/connection-test",
                headers={"Authorization": f"Bearer {TEST_OPERATOR_TOKEN}"},
            )

        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(authorized.status_code, 200)
        self.assertEqual(authorized.json()["bot"]["username"], "test_bot")
        self.assertNotIn(TEST_OPERATOR_TOKEN, authorized.text)
        connection_check.assert_called_once_with()

    def test_test_notification_requires_operator_authentication(self):
        with patch.object(main, "send_test_notification") as send_test:
            unauthorized = self.client.post("/api/telegram/test")
            authorized = self.client.post(
                "/api/telegram/test",
                headers={"Authorization": f"Bearer {TEST_OPERATOR_TOKEN}"},
            )

        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(authorized.status_code, 200)
        self.assertEqual(authorized.json()["status"], "success")
        send_test.assert_called_once_with()

    def test_cookie_test_notification_requires_csrf(self):
        with (
            patch.object(
                main,
                "OPERATOR_ALLOWED_ORIGINS",
                (TEST_OPERATOR_ORIGIN,),
            ),
            patch.object(main, "send_test_notification") as send_test,
        ):
            session_id, _ = main._create_operator_session(TEST_OPERATOR_ID)
            self.client.cookies.set(
                main.OPERATOR_SESSION_COOKIE,
                session_id,
            )
            response = self.client.post(
                "/api/telegram/test",
                headers={"Origin": TEST_OPERATOR_ORIGIN},
            )

        self.assertEqual(response.status_code, 403)
        send_test.assert_not_called()


class DynamicThresholdSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "settings.sqlite3"
        self.db_patch = patch.object(main, "SETTINGS_DB_PATH", self.db_path)
        self.db_patch.start()
        self.manager = TelegramAlertManager(main.DEFAULT_APP_SETTINGS["thresholds"])
        self.manager_patch = patch.object(main, "telegram_alert_manager", self.manager)
        self.manager_patch.start()

    def tearDown(self):
        self.manager_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_voltage_and_current_classification_and_telegram_recovery(self):
        manager = TelegramAlertManager(
            {
                "voltage": {
                    "warningMin": 11.4,
                    "warningMax": 12.6,
                    "criticalMin": 10.8,
                    "criticalMax": 13.2,
                },
                "current": {"warningMax": 5.0, "criticalMax": 8.0},
                "temperature": {"warningMax": 50.0, "criticalMax": 65.0},
            }
        )
        self.assertEqual(classify_voltage(12.0), "normal")
        self.assertEqual(classify_voltage(11.3), "warning")
        self.assertEqual(classify_voltage(10.7), "critical")
        self.assertEqual(classify_voltage(12.7), "warning")
        self.assertEqual(classify_voltage(13.3), "critical")
        self.assertEqual(classify_current(5.0), "normal")
        self.assertEqual(classify_current(5.1), "warning")
        self.assertEqual(classify_current(8.1), "critical")

        with patch("telegram_alert.send_telegram_message") as send_message:
            self.assertFalse(manager.observe_voltage(12.0))
            self.assertTrue(manager.observe_voltage(11.1))
            self.assertTrue(manager.observe_voltage(10.5))
            self.assertTrue(manager.observe_voltage(12.0))
            self.assertFalse(manager.observe_current(4.0))
            self.assertTrue(manager.observe_current(6.0))
            self.assertTrue(manager.observe_current(9.0))
            self.assertTrue(manager.observe_current(4.0))
            self.assertEqual(manager.deliver_pending(), 6)

        messages = [call.args[0] for call in send_message.call_args_list]
        self.assertIn("VOLTAGE WARNING (UNDERVOLTAGE)", messages[0])
        self.assertIn("CRITICAL TRANSFORMER VOLTAGE FAULT (UNDERVOLTAGE)", messages[1])
        self.assertIn("VOLTAGE RECOVERED", messages[2])
        self.assertIn("CURRENT WARNING", messages[3])
        self.assertIn("CRITICAL TRANSFORMER CURRENT FAULT", messages[4])
        self.assertIn("CURRENT RECOVERED", messages[5])

    def test_settings_persist_in_sqlite_and_update_telegram_thresholds(self):
        initial = main.get_settings()
        self.assertFalse(initial["has_saved"])
        self.assertEqual(
            initial["data"]["thresholds"]["temperature"],
            {"warningMax": 50.0, "criticalMax": 65.0},
        )

        payload = main.SettingsPayload.model_validate(
            {
                "thresholds": {
                    "voltage": {
                        "warningMin": 11.0,
                        "warningMax": 12.8,
                        "criticalMin": 10.2,
                        "criticalMax": 13.5,
                    },
                    "current": {"warningMax": 3.5, "criticalMax": 6.0},
                    "temperature": {"warningMax": 30.0, "criticalMax": 40.0},
                }
            }
        )
        updated = main.update_settings(payload)
        self.assertEqual(updated["status"], "success")
        self.assertEqual(
            self.manager.get_thresholds()["temperature"],
            {"warningMax": 30.0, "criticalMax": 40.0},
        )

        reloaded = main.get_settings()
        self.assertTrue(reloaded["has_saved"])
        self.assertEqual(
            reloaded["data"]["thresholds"]["voltage"],
            {
                "warningMin": 11.0,
                "warningMax": 12.8,
                "criticalMin": 10.2,
                "criticalMax": 13.5,
            },
        )
        self.assertEqual(
            reloaded["data"]["thresholds"]["current"],
            {"warningMax": 3.5, "criticalMax": 6.0},
        )
        self.assertEqual(
            reloaded["data"]["thresholds"]["temperature"],
            {"warningMax": 30.0, "criticalMax": 40.0},
        )

        # Simulate incoming sensor readings after threshold update (Test 4 & 5)
        class FakeInsertQuery:
            def __init__(self, row):
                self.row = row

            def execute(self):
                return SimpleNamespace(data=[self.row])

        class FakeSensorTable:
            def insert(self, readings):
                return FakeInsertQuery(
                    {
                        **readings,
                        "created_at": "2026-12-11T08:00:00+00:00",
                    }
                )

        fake_supabase = SimpleNamespace(table=lambda _name: FakeSensorTable())
        with (
            patch.object(main, "supabase", fake_supabase),
            patch("telegram_alert.send_telegram_message") as send_message,
        ):
            bg1 = BackgroundTasks()
            main.receive_sensor_data(
                main.SensorData(temperature=35.0, voltage=12.0, current=2.0),
                bg1,
            )
            self.assertEqual(len(bg1.tasks), 1)
            self.manager.deliver_pending()

            bg2 = BackgroundTasks()
            main.receive_sensor_data(
                main.SensorData(temperature=42.0, voltage=10.5, current=4.0),
                bg2,
            )
            self.assertEqual(len(bg2.tasks), 1)
            self.manager.deliver_pending()

            # Restore defaults (Test 6)
            main.update_settings(
                main.SettingsPayload.model_validate(main.DEFAULT_APP_SETTINGS)
            )
            bg3 = BackgroundTasks()
            main.receive_sensor_data(
                main.SensorData(temperature=35.0, voltage=12.0, current=2.0),
                bg3,
            )
            self.assertEqual(len(bg3.tasks), 1)
            self.manager.deliver_pending()

        sent = [call.args[0] for call in send_message.call_args_list]
        self.assertIn("TRANSFORMER TEMPERATURE WARNING", sent[0])
        self.assertIn("CRITICAL TRANSFORMER FAULT", sent[1])
        self.assertIn("VOLTAGE WARNING (UNDERVOLTAGE)", sent[2])
        self.assertIn("CURRENT WARNING", sent[3])
        self.assertIn("TEMPERATURE RECOVERED", sent[4])
        self.assertIn("VOLTAGE RECOVERED", sent[5])
        self.assertIn("CURRENT RECOVERED", sent[6])

    def test_invalid_threshold_relationships_are_rejected(self):
        with self.assertRaises(ValidationError):
            main.SettingsPayload.model_validate(
                {
                    "thresholds": {
                        "voltage": {
                            "warningMin": 12.6,
                            "warningMax": 11.4,
                            "criticalMin": 10.8,
                            "criticalMax": 13.2,
                        },
                        "current": {"warningMax": 5.0, "criticalMax": 8.0},
                        "temperature": {"warningMax": 50.0, "criticalMax": 65.0},
                    }
                }
            )
        with self.assertRaises(ValidationError):
            main.SettingsPayload.model_validate(
                {
                    "thresholds": {
                        "voltage": {
                            "warningMin": 11.4,
                            "warningMax": 12.6,
                            "criticalMin": 10.8,
                            "criticalMax": 13.2,
                        },
                        "current": {"warningMax": 8.0, "criticalMax": 5.0},
                        "temperature": {"warningMax": 50.0, "criticalMax": 65.0},
                    }
                }
            )
