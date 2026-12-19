import hashlib
import json
import os
import unittest
import database

if database.settings.cloud:
    raise unittest.SkipTest("Run run_tests.py to isolate tests from your Supabase settings")
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from guntur_data import WEATHER, ROOT, clean_weather, load_inputs
from health_graph import NODES
from indicators import weekly, weather_metrics, project
from weather import app

client = TestClient(app)
ANALYZE = "/api/v1/analyze/guntur"
SIMULATE = "/api/v1/simulate/guntur"


def checksums():
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in ROOT.glob("*_50_rows.csv")}


class HealthTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        database = patch("reports.DATABASE", self.temp / "test.sqlite3")
        database.start()
        self.addCleanup(database.stop)

    def post(self, body, endpoint=SIMULATE):
        response = client.post(endpoint, json=body)
        self.assertEqual(response.status_code, 200, response.text[:400])
        data = response.json()
        json.dumps(data, allow_nan=False)
        return data

    def test_csv(self):
        data = load_inputs()
        self.assertEqual(data["dataset_summary"]["valid_records"], 50)
        self.assertEqual(data["cleaned_data"][0]["date"], "2026-06-01")
        self.assertEqual(data["dataset_summary"]["source"], ["simulated"])
        self.assertEqual(data["inventory"]["available_beds"], 31)

    def test_cleaning(self):
        df = pd.read_csv(WEATHER)
        with self.assertRaisesRegex(ValueError, "rain_mm"):
            clean_weather(df.drop(columns="rain_mm"))
        df.loc[1, "temperature_c"] = None
        df.loc[2, "humidity_pct"] = 120
        summary, rows = clean_weather(pd.concat([df, df.head(1)]))
        self.assertEqual(summary["missing_values"], 1)
        self.assertEqual(summary["duplicate_records"], 1)
        self.assertEqual(summary["missing_days"], 2)
        self.assertEqual(summary["invalid_records"], 2)
        self.assertIsNone(weather_metrics(rows[:5])["last_seven_days"])

    def test_missing_cases(self):
        with patch("guntur_data.CASES", self.temp / "missing_cases.csv"):
            data = self.post({}, ANALYZE)
        self.assertIsNone(data["disease_analysis"]["dengue"]["current"])
        self.assertIsNone(data["shortages"])
        self.assertIn("growth", data["risk_scores"]["dengue"]["missing"])
        self.assertIn("data_quality", [a["category"] for a in data["alerts"]])

    def test_zero_previous(self):
        result = weekly([3, 0, 6])
        self.assertIsNone(result["growth_pct"])
        self.assertEqual(result["trend"], "increasing")
        self.assertIsNone(project({"dengue":weekly([0, 1, None])})["required"])

    def test_automatic_without_keys(self):
        with patch.dict(os.environ, {}, clear=True), patch("weather.fetch", side_effect=AssertionError):
            report = self.post({}, ANALYZE)
        self.assertEqual(report["mode"], "dataset")
        self.assertEqual(report["weather_analysis"]["total_rain_mm"], 315.2)
        self.assertEqual(report["latest_week"]["rain_mm"], 52)
        self.assertEqual(len(report["risk_scores"]), 5)
        self.assertTrue(all(0 <= x["score"] <= 100 for x in report["risk_scores"].values()))
        self.assertTrue(all(a["human_approval_required"] for a in report["alerts"]))
        self.assertNotIn("cleaned_data", report)
        trace = report["execution"]
        self.assertEqual(len(trace), 12)
        self.assertEqual({x["node"] for x in trace}, set(NODES))
        self.assertTrue(all(x["status"] == "completed" and x["duration_ms"] >= 0 for x in trace))
        self.assertEqual(trace[-1]["node"], "coordinator")

    def test_rain(self):
        data = self.post({"mode":"heavy_rainfall"})
        self.assertEqual(data["latest_week"]["rain_mm"], 297)
        self.assertGreater(data["comparison"]["changes"]["risk_points"]["waterborne"], 0)
        self.assertTrue(any("rain_mm" in x["reason"] for x in data["anomalies"]["findings"]))

    def test_heat(self):
        data = self.post({"mode":"heatwave"})
        self.assertEqual(data["latest_week"]["hot_days"], 7)
        self.assertGreater(data["comparison"]["changes"]["risk_points"]["heat_illness"], 0)

    def test_surge(self):
        data = self.post({"mode":"disease_surge"})
        self.assertEqual(data["disease_analysis"]["dengue"]["current"], 81)
        self.assertTrue(any("dengue" in x["reason"] for x in data["anomalies"]["findings"]))
        self.assertGreater(data["comparison"]["changes"]["requirements"]["medicine_units"], 0)

    def test_shortage(self):
        data = self.post({"mode":"hospital_shortage"})
        self.assertTrue(all(x > 0 for x in data["shortages"].values()))
        self.assertIn("hospital_capacity", [a["category"] for a in data["alerts"]])
        saved = client.get("/api/v1/report/guntur").json()
        self.assertEqual(saved["mode"], "dataset")
        self.assertEqual(saved["hospital_readiness"]["available_beds"], 31)

    def test_optional_custom_and_files(self):
        before = checksums()
        data = self.post({"mode":"custom", "case_count":0, "available_beds":0, "rain_mm":0})
        self.assertEqual(data["latest_week"]["rain_mm"], 0)
        self.assertEqual(data["disease_analysis"]["dengue"]["current"], 0)
        self.assertEqual(data["hospital_readiness"]["available_beds"], 0)
        self.assertEqual(self.post({"mode":"dataset"})["latest_week"]["rain_mm"], 52)
        self.assertEqual(before, checksums())

    def test_input_errors(self):
        for key, value in [("available_beds",161), ("rain_mm",-1), ("humidity_pct",105),
                           ("case_count",1.5), ("temperature_c","Infinity"), ("medicine_units",True)]:
            self.assertEqual(client.post(SIMULATE, json={"mode":"custom",key:value}).status_code, 422)
        self.assertEqual(client.post(ANALYZE,json={"mode":"dataset","rain_mm":100}).status_code,422)
        with patch("health_graph.load_inputs", side_effect=ValueError("Bad schema")):
            failed = client.post(ANALYZE, json={})
        self.assertEqual(failed.status_code,503)
        self.assertEqual(failed.json()["detail"]["execution"][0]["status"], "failed")

    def test_routes(self):
        for route in ["/", "/health", "/openapi.json", "/docs", "/datasets", "/datasets/Guntur",
                      "/api/v1/dataset/guntur", "/api/v1/dataset/guntur/preview", "/api/v1/weather/guntur",
                      "/api/v1/diseases/guntur", "/api/v1/hospitals/guntur", "/api/v1/agents"]:
            self.assertEqual(client.get(route).status_code, 200, route)
        self.assertEqual(client.get("/datasets").json()["total_rows"], 250)
        with patch("weather.fetch", side_effect=ValueError("missing week")):
            data = client.get("/api/v1/weather/guntur?mode=live").json()
            self.assertEqual(data["source"], "simulated")
            self.assertTrue(data["fallback_reason"])

    def test_all_districts_and_scenarios(self):
        before = checksums()
        overview = client.get("/api/v1/overview").json()["districts"]
        self.assertEqual(len(overview), 5)
        for item in overview:
            district = item["district"]
            slug = district.lower()
            data = self.post({}, "/api/v1/analyze/" + district)
            self.assertEqual(data["district"], district)
            self.assertEqual(data["risk_summary"], item["risk"])
            self.assertEqual(data["dataset_summary"]["filename"], slug + "_50_rows.csv")
            self.assertEqual(data["dataset_summary"]["valid_records"], 50)
            self.assertEqual(data["dataset_summary"]["warnings"], [])
            self.assertEqual(len(data["execution"]), 12)
            for route in ["weather", "diseases", "hospitals", "dataset"]:
                self.assertEqual(client.get(f"/api/v1/{route}/{slug}").status_code, 200)
            for mode in ["heavy_rainfall", "heatwave", "disease_surge", "hospital_shortage", "custom"]:
                options = {"mode":mode}
                if mode == "custom":
                    options.update(disease="malaria", case_count=100)
                scenario = self.post(options, "/api/v1/simulate/" + slug)
                self.assertEqual(scenario["comparison"]["original"]["risk"], data["risk_summary"])
                self.assertEqual(scenario["district"], district)
            self.assertEqual(client.get("/api/v1/report/" + slug).json()["report_id"], data["report_id"])
            self.assertEqual(len(client.get("/api/v1/reports?district=" + slug).json()), 6)
        self.assertEqual(client.get("/api/v1/dataset/unknown").status_code, 422)
        self.assertEqual(before, checksums())

    def test_durable_idempotent_review(self):
        report = self.post({}, ANALYZE)
        alert_id = report["alerts"][0]["id"]
        url = "/api/v1/reports/" + report["report_id"]
        action = f"{url}/alerts/{alert_id}/review"
        decision = dict(status="approved", reviewer="Demo reviewer", note="Checked")
        self.assertEqual(client.post(action,json={"status":"approved","reviewer":" "}).status_code, 422)
        first = client.post(action, json=decision)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(client.post(action, json=decision).json(), first.json())
        self.assertEqual(client.post(action, json=dict(decision, status="dismissed")).status_code, 409)
        with TestClient(app) as reopened:
            self.assertEqual(reopened.get(url).json()["alerts"][0]["reviewer"], "Demo reviewer")
            self.assertEqual(len(reopened.get("/api/v1/alerts?status=approved").json()), 1)
        repeated = self.post({}, ANALYZE)
        self.assertEqual(repeated["report_id"], report["report_id"])
        self.assertEqual(repeated["pending_reviews"], len(report["alerts"])-1)
        self.assertEqual(len(client.get("/api/v1/reports").json()), 1)
        simulation = self.post({"mode":"heatwave"})
        self.assertTrue(all(item["status"]=="pending" for item in simulation["alerts"]))
        self.assertEqual(client.get("/api/v1/reports/unknown").status_code, 404)

    def test_review_collision(self):
        from concurrent.futures import ThreadPoolExecutor
        report = self.post({}, ANALYZE)
        alert_id = report["alerts"][0]["id"]
        action = f"/api/v1/reports/{report['report_id']}/alerts/{alert_id}/review"

        def submit(choice):
            return client.post(action, json={"status":choice, "reviewer":"Tester"}).status_code

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(submit, ["approved","dismissed"])), [200,409])
