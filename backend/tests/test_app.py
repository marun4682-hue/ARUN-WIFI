import os
import tempfile
import unittest
from unittest.mock import patch

# Isolate the database before importing the application.
_tmp = tempfile.TemporaryDirectory()
os.environ["ARUN_WIFI_DB"] = os.path.join(_tmp.name, "test.sqlite3")
os.environ["ARUN_WIFI_PAYMENTS_ENABLED"] = "false"

from backend.app import app, PACKAGES


class ArunWifiApiTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        self.client = app.test_client()

    def test_health_endpoint(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])

    def test_config_exposes_fixed_packages_but_no_payment_key(self):
        response = self.client.get("/api/config")
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(data["payments_enabled"])
        self.assertEqual(data["key_id"], "")
        self.assertEqual(data["packages"]["day"]["amount"], 1000)
        self.assertEqual(data["packages"]["20"]["amount"], 10000)
        self.assertEqual(data["packages"]["30"]["amount"], 15000)

    def test_create_order_is_disabled_by_default(self):
        response = self.client.post("/api/create-order", json={
            "phone": "9876543210", "package_id": "day"
        })
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.get_json()["ok"])

    def test_invalid_phone_is_rejected_before_gateway_call(self):
        with patch("backend.app.PAYMENTS_ENABLED", True):
             response = self.client.post("/api/create-order", json={
                 "phone": "123", "package_id": "day"
             })
        self.assertEqual(response.status_code, 400)

    def test_unknown_package_is_rejected_before_gateway_call(self):
        with patch("backend.app.PAYMENTS_ENABLED", True):
             response = self.client.post("/api/create-order", json={
                 "phone": "9876543210", "package_id": "999"
             })
        self.assertEqual(response.status_code, 400)

    def test_package_prices_and_durations_are_server_controlled(self):
        self.assertEqual(PACKAGES["day"], {"amount": 1000, "days": 1, "label": "১ দিন"})
        self.assertEqual(PACKAGES["20"]["amount"], 10000)
        self.assertEqual(PACKAGES["30"]["amount"], 15000)


if __name__ == "__main__":
    unittest.main()


    def test_paid_order_gets_server_calculated_expiry(self):
        from datetime import datetime, timezone
        from backend.app import db, activate_paid_order
        now = datetime.now(timezone.utc)
        with db() as conn:
            conn.execute("""INSERT INTO orders
                (order_id, phone, package_id, amount, status, created_at)
                VALUES (?, ?, ?, ?, 'created', ?)""",
                ("order_test_day", "9876543210", "day", 1000, now.isoformat()))
        payment = {"amount": 1000, "currency": "INR", "status": "captured"}
        activate_paid_order("order_test_day", "pay_test_day", payment)
        with db() as conn:
            row = conn.execute("SELECT status, expires_at FROM orders WHERE order_id=?",
                               ("order_test_day",)).fetchone()
        self.assertEqual(row["status"], "paid")
        expiry = datetime.fromisoformat(row["expires_at"])
        self.assertGreaterEqual((expiry - now).total_seconds(), 23 * 60 * 60)

    def test_paid_order_cannot_be_activated_with_wrong_amount(self):
        from backend.app import db, activate_paid_order
        from datetime import datetime, timezone
        with db() as conn:
            conn.execute("""INSERT INTO orders
                (order_id, phone, package_id, amount, status, created_at)
                VALUES (?, ?, ?, ?, 'created', ?)""",
                ("order_test_bad", "9876543210", "day", 1000,
                 datetime.now(timezone.utc).isoformat()))
        with self.assertRaises(ValueError):
            activate_paid_order("order_test_bad", "pay_test_bad",
                                {"amount": 1, "currency": "INR", "status": "captured"})

    def test_invalid_webhook_signature_is_rejected(self):
        with patch("backend.app.WEBHOOK_SECRET", "test-webhook-secret"):
            response = self.client.post(
                "/api/webhook/razorpay",
                data=b'{"event":"payment.captured"}',
                content_type="application/json",
                headers={"X-Razorpay-Signature": "invalid",
                         "X-Razorpay-Event-Id": "evt_invalid"}
            )
        self.assertEqual(response.status_code, 400)
