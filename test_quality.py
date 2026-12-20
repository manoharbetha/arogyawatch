"""Additional regression checks. Use run_tests.py to force local operation."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sqlite3

import httpx
from fastapi.testclient import TestClient
import database
import reports
import weather
from guntur_data import POINTS, Scenario, load_inputs
from health_graph import execute, NODES
from indicators import score_disease, weekly, weather_metrics, WEIGHTS

if database.settings.cloud:
    raise unittest.SkipTest("Use run_tests.py for the isolated suite")


class QualityChecks(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(reports, "DATABASE", Path(folder) / "tests.db"))
        self.c = self.enterContext(TestClient(weather.app))

    def test_forecast_inclusive_cold_and_heat(self):
        r = self.c.get("/weather/Guntur?mode=simulated&cold_c=28&hot_c=36").json()
        self.assertTrue(r["current"]["extreme_heat"])
        self.assertTrue(r["forecast"]["days"][0]["extreme_cold"])
        self.assertTrue(r["forecast"]["days"][0]["extreme_heat"])
        self.assertEqual(r["forecast"]["rain_mm"], 10)
        self.assertIsNone(r["fallback_reason"])

    def test_malformed_provider_input_falls_back(self):
        for field, value in [("rain_sum", [0]*6), ("rain_sum", [-1]*7),
                             ("temperature_2m_min", [60]*7), ("temperature_2m_max", [None]*7),
                             ("rain_sum", [float("nan")]*7)]:
            data = deepcopy(weather.sample("Guntur"))
            data["daily"][field] = value
            with self.subTest(field=field, value=value), patch("weather.fetch", return_value=data):
                r = self.c.get("/weather/Guntur").json()
                self.assertEqual(r["source"], "simulated")
                self.assertTrue(r["fallback_reason"])

    def test_dates_must_be_seven_consecutive_days(self):
        for dates in [["2026-06-01"]*7, ["bad"]*7,
                      [(date(2026,6,1) + timedelta(days=i)).isoformat() for i in (0,1,2,4,5,6,7)]]:
            data = weather.sample("Guntur")
            data["daily"]["time"] = dates
            with self.subTest(first=dates[0]), patch("weather.fetch", return_value=data):
                result = self.c.get("/weather/Guntur").json()
                self.assertEqual(result["source"], "simulated")
                self.assertTrue(result["fallback_reason"])

    def test_provider_request_contract(self):
        response = httpx.Response(200, json=weather.sample("Guntur"),
                                  request=httpx.Request("GET","https://api.open-meteo.com"))
        with patch.object(weather.httpx, "get", return_value=response) as provider:
            self.assertEqual(weather.get_weather("Guntur")["source"], "live")
        args = provider.call_args.kwargs
        self.assertLessEqual(args["timeout"], 5)
        self.assertEqual(args["params"]["forecast_days"], 7)
        self.assertEqual(args["params"]["timezone"], "Asia/Kolkata")

    def test_missing_weather_day_is_not_zero(self):
        rows = load_inputs("Guntur")["cleaned_data"]
        del rows[-3]
        self.assertIsNone(weather_metrics(rows)["last_seven_days"])

    def test_score_boundaries_and_missing_coverage(self):
        for name, weights in WEIGHTS.items():
            self.assertEqual(sum(weights), 100)
            for value, expected in [(0, "Normal"), (0.3, "Watch"), (0.6, "High Alert"),
                                    (0.8, "Critical"), (1.5, "Critical")]:
                week = dict(rain_mm=140*value, humidity_pct=40+50*value,
                            mean_c=25+20*value, hot_days=7*value)
                history = dict(current=100+100*value, historical_average=100, growth_pct=100*value)
                result = score_disease(name, week, history)
                self.assertEqual(result["band"], expected)
                self.assertEqual(result["score"], min(100, round(value*100, 1)))
            missing = score_disease(name, None, weekly([None]*7))
            self.assertIsNone(missing["score"])
            self.assertEqual(missing["band"], "Unavailable")
            self.assertEqual(missing["available_weight_pct"], 0)

    def test_guntur_golden_results(self):
        base = execute(Scenario())
        report = base["final_report"]
        self.assertEqual(report["risk_summary"]["dengue"]["score"], 49.3)
        self.assertEqual(report["latest_week"]["rain_mm"], 52)
        changed = execute(Scenario(mode="heavy_rainfall"), base)["final_report"]
        self.assertEqual(changed["latest_week"]["rain_mm"], 297)
        self.assertEqual(changed["risk_summary"]["dengue"]["score"], 65)
        self.assertEqual(changed["risk_summary"]["waterborne"]["score"], 62.3)
        self.assertEqual(changed["demand_forecast"], report["demand_forecast"])
        self.assertEqual(base["cleaned_data"], load_inputs()["cleaned_data"])

    def test_twelve_distinct_steps_and_joins(self):
        result = execute(Scenario())["final_report"]
        nodes = [r["node"] for r in result["execution"]]
        self.assertCountEqual(nodes, NODES.keys())
        self.assertEqual(nodes[0], "dataset_extraction")
        self.assertEqual(set(nodes[1:5]), {"hospital_check", "anomaly_detection",
                                         "weather_intelligence", "disease_surveillance"})
        self.assertEqual(nodes[5], "disease_risk")
        self.assertEqual(set(nodes[6:8]), {"geospatial", "demand_projection"})
        self.assertEqual(nodes[8:], ["resource_review","action_planning","alert_generation","coordinator"])

    def test_openapi_and_static_files(self):
        spec = self.c.get("/openapi.json").json()
        self.assertIn("post", spec["paths"]["/api/v1/simulate/{district}"])
        self.assertIn("get", spec["paths"]["/api/v1/session"])
        self.assertNotIn("post", spec["paths"]["/api/v1/session"])
        for url in ["/docs","/ready","/demo","/map/region.json","/assets/dashboard.css",
                    "/assets/dashboard.js","/assets/map.js","/assets/ui.js"]:
            response = self.c.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertGreater(len(response.content), 5)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("frame-ancestors 'none'", self.c.get("/demo").headers["content-security-policy"])

    def test_reports_and_alerts_rollback_together(self):
        report = execute(Scenario())["final_report"]
        report["alerts"][0]["id"] = None
        with self.assertRaises(sqlite3.IntegrityError):
            reports.save(report)
        self.assertEqual(reports.history(), [])
        self.assertEqual(reports.queue(), [])

    def test_parallel_reruns_produce_one_report(self):
        report = execute(Scenario())["final_report"]
        with ThreadPoolExecutor(6) as group:
            ids = list(group.map(lambda _: reports.save(report)["report_id"], range(12)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len(reports.history()), 1)
        self.assertEqual(len(reports.queue()), len(report["alerts"]))

    def test_no_partial_save_after_failed_input(self):
        with patch("health_graph.load_inputs", side_effect=OSError("unavailable")):
            response = self.c.post("/api/v1/analyze/Guntur", json={})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(reports.history(), [])

    def test_invalid_review_does_not_change_queue(self):
        r = reports.save(execute(Scenario())["final_report"])
        url = "/api/v1/reports/" + r["report_id"] + "/alerts/" + r["alerts"][0]["id"] + "/review"
        for decision in [{"status":"approved"}, {"status":"pending","reviewer":"Tester"},
                         {"status":"approved","reviewer":"Tester","note":"x"*501}]:
            self.assertEqual(self.c.post(url, json=decision).status_code, 422)
        self.assertEqual(len(reports.queue(status="pending")), len(r["alerts"]))

    def test_overview_never_writes_reports(self):
        view = self.c.get("/api/v1/overview").json()
        self.assertEqual({d["district"] for d in view["districts"]}, set(POINTS))
        self.assertEqual(reports.history(), [])

    def test_exact_data_parity(self):
        for district in POINTS:
            data = self.c.get("/datasets/"+district).json()["rows"]
            for record, clean in zip(data, load_inputs(district)["cleaned_data"], strict=True):
                self.assertEqual({k:record[k] for k in clean}, clean)
