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
