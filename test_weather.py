import unittest
import database

if database.settings.cloud:
    raise unittest.SkipTest("Run run_tests.py to isolate tests from your Supabase settings")
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from weather import app, POINTS, sample, weather_node

client = TestClient(app)


class WeatherTests(unittest.TestCase):
    def test_samples(self):
        for district in POINTS:
            data = client.get(f"/weather/{district}?mode=simulated").json()
            self.assertEqual(data["source"], "simulated")
            days = data["forecast"]["days"]
            self.assertEqual(len(days), 7)
            self.assertEqual(data["forecast"]["rain_mm"], sum(d["rain_mm"] for d in days))

    def test_node_and_inclusive_heat(self):
        with patch("weather.fetch", return_value=sample("Kurnool")):
            data = weather_node({"district": "Kurnool", "hot_c": 41})
        self.assertEqual(data["source"], "live")
        self.assertTrue(data["current"]["extreme_heat"])
        self.assertEqual(data["forecast"]["rain_mm"], 1)

    def test_failures(self):
        for error in (httpx.ReadTimeout("timeout"), httpx.ConnectError("offline"), ValueError()):
            with patch("weather.fetch", side_effect=error):
                data = client.get("/weather/Guntur").json()
                self.assertEqual(data["source"], "simulated")
                self.assertTrue(data["fallback_reason"])

    def test_validation(self):
        self.assertEqual(client.get("/weather/Unknown").status_code, 422)
        self.assertEqual(client.get("/weather/Guntur?hot_c=5").status_code, 422)

