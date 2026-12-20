"""Mixed traffic for the disposable app created by run_load.py."""
import os
from itertools import count, cycle
from locust import HttpUser, task, between, events

TARGET = os.environ["AROGYA_TEST_TARGET"]
if not TARGET.startswith("http://127.0.0.1:") or not TARGET.rsplit(":", 1)[1].isdigit():
    raise RuntimeError("Use qa/run_load.py to create a loopback target")

DISTRICTS = ["Guntur", "Krishna", "Visakhapatnam", "Kurnool", "Nellore"]
MODES = ["heatwave", "heavy_rainfall", "disease_surge", "hospital_shortage"]
NEXT_USER = count()


def valid_report(data, district, mode):
    trace = data["execution"]
    return (data["district"] == district and data["mode"] == mode and len(trace) == 12
            and len({node["node"] for node in trace}) == 12
            and all(node["status"] == "completed" for node in trace)
            and len(data["risk_summary"]) == 5
            and all(0 <= item["score"] <= 100 for item in data["risk_summary"].values())
            and bool(data["report_id"]))


@events.test_start.add_listener
def check_target(environment, **kwargs):
    if environment.host != TARGET:
        raise RuntimeError("Unexpected load target")


class DashboardUser(HttpUser):
    wait_time = between(0.3, 0.8)

    def on_start(self):
        if self.host != TARGET:
            raise RuntimeError("Use the local runner")
        self.client.headers.update({"Authorization": "Bearer " + os.environ["AROGYA_TEST_TOKEN"]})
        self.index = next(NEXT_USER)
        self.actions = cycle(["report", "weather", "analyze", "reports", "alerts",
                              "overview", "report", "simulate", "hospitals", "diseases"])
        for _ in range(self.index % 10):
            next(self.actions)
        self.mode_index = self.index
        self.turn = 0

    def request_json(self, path, label, validate, body=None):
        method = "POST" if body is not None else "GET"
        with self.client.request(method, path, name=label, json=body, timeout=30,
                                 allow_redirects=False, catch_response=True) as response:
            if response.status_code != 200:
                response.failure("HTTP " + str(response.status_code))
                return
            try:
                if not validate(response.json()):
                    response.failure("Incorrect result: " + label)
            except (ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
                response.failure("Invalid JSON contract: " + type(exc).__name__)

    @task
    def browse(self):
        action = next(self.actions)
        district = DISTRICTS[(self.index + self.turn + self.turn // 10) % len(DISTRICTS)]
        self.turn += 1
        if action == "weather":
            self.request_json(f"/weather/{district}?mode=simulated", "weather",
                lambda r: r["district"] == district and r["source"] == "simulated"
                and len(r["forecast"]["days"]) == 7
                and sum(d["rain_mm"] for d in r["forecast"]["days"]) == r["forecast"]["rain_mm"])
        elif action == "overview":
            self.request_json("/api/v1/overview", action,
                lambda r: {d["district"] for d in r["districts"] if d["records"] == 50} == set(DISTRICTS))
        elif action in ("report", "analyze"):
            self.request_json(f"/api/v1/{action}/{district}", action,
                lambda r: valid_report(r, district, "dataset"), {} if action == "analyze" else None)
        elif action == "simulate":
            mode = MODES[self.mode_index % len(MODES)]
            self.mode_index += 1
            self.request_json(f"/api/v1/simulate/{district}", action,
                lambda r: valid_report(r, district, mode) and "changes" in r["comparison"], {"mode": mode})
        elif action == "reports":
            self.request_json("/api/v1/reports", action,
                lambda r: {item["district"] for item in r if item["mode"] == "dataset"} == set(DISTRICTS))
        elif action == "alerts":
            self.request_json("/api/v1/alerts?status=pending", action,
                lambda r: len(r) >= 26 and all(a["status"] == "pending" for a in r))
        elif action == "hospitals":
            self.request_json(f"/api/v1/hospitals/{district}", action,
                lambda r: r["district"] == district and r["hospital_readiness"]["available_beds"] >= 0)
        elif action == "diseases":
            self.request_json(f"/api/v1/diseases/{district}", action,
                lambda r: r["district"] == district and len(r["disease_analysis"]) == 5)
