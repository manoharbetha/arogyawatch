"""District LangGraph workflow. All nodes are deterministic Python."""
import operator
from copy import deepcopy
from datetime import datetime, timezone
from time import perf_counter
from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, START, END

from guntur_data import Scenario, load_inputs, simulate, POINTS, source_paths
from indicators import (weather_metrics, weekly, score_disease, detect, project, gaps,
                        OCCUPANCY_ALERT, RESOURCES)


class State(TypedDict, total=False):
    district: str
    options: Scenario
    snapshot: dict
    dataset_summary: dict
    cleaned_data: list
    cases: dict
    inventory: dict | None
    changed_days: list
    weather_analysis: dict
    disease_analysis: dict
    hospital_readiness: dict
    anomalies: dict
    risk_scores: dict
    geographic_analysis: dict
    demand_forecast: dict
    resource_requirements: dict
    preventive_actions: list
    alerts: list
    final_report: dict
    trace: Annotated[list, operator.add]


def extract(s):
    data = deepcopy(s["snapshot"]) if "snapshot" in s else load_inputs(s["district"])
    return {**data, "changed_days": simulate(data, s["options"])}


def weather(s):
    metrics = weather_metrics(s["cleaned_data"])
    metrics["source"] = "scenario simulation" if s.get("changed_days") else s["dataset_summary"]["source"]
    return {"weather_analysis": metrics}


def surveillance(s):
    return {"disease_analysis": {key: weekly(series) for key, series in s["cases"].items()}}


def readiness(s):
    stock = s["inventory"]
    if not stock:
        return {"hospital_readiness": {"status": "unavailable"}}
    percentage = round(100 * stock["occupied_beds"] / stock["total_beds"], 2)
    return {"hospital_readiness": {**stock, "occupancy_pct": percentage,
            "status": "capacity review" if percentage >= OCCUPANCY_ALERT else "below occupancy threshold",
            "review_threshold_pct": OCCUPANCY_ALERT, "source": "simulated"}}


def anomalies(s):
    return {"anomalies": detect(s["cleaned_data"], s["cases"], s["dataset_summary"]["warnings"])}


def risk(s):
    week = s["weather_analysis"]["last_seven_days"]
    return {"risk_scores": {key: score_disease(key, week, counts)
                            for key, counts in s["disease_analysis"].items()}}


def geography(s):
    return {"geographic_analysis": {"district": s["district"], "level": "district",
            "representative_coordinates": POINTS[s["district"]],
            "bands": {k: v["band"] for k, v in s["risk_scores"].items()},
            "limitation": "No village or coordinate fields in this CSV."}}


def forecast(s):
    return {"demand_forecast": project(s["disease_analysis"])}


def resources(s):
    return {"resource_requirements": gaps(s["inventory"], s["demand_forecast"]["required"])}


CHECKLIST = {
    "dengue": ("Vector control", "Review standing water inspection coverage"),
    "malaria": ("Vector control", "Review local surveillance and inspection logs"),
    "chikungunya": ("Surveillance", "Verify weekly reports and review vector survey coverage"),
    "waterborne": ("Water and sanitation", "Review water quality monitoring logs"),
    "heat_illness": ("District operations", "Review shade and drinking water availability"),
}
TIMELINES = {"Critical": "2 hours", "High Alert": "today", "Watch": "48 hours", "Normal": "next week"}


def actions(s):
    items = []

    def add(category, band, department, action, evidence):
        items.append(dict(category=category, priority=band, responsible_department=department,
                          action=action, evidence=evidence, review_within=TIMELINES[band],
                          human_approval_required=True))

    for key, result in s["risk_scores"].items():
        if result["band"] in TIMELINES:
            department, task = CHECKLIST[key]
            add("disease", result["band"], department, f"{key}: {task}", {"index": result["score"]})
    week = s["weather_analysis"]["last_seven_days"]
    if week and (week["hot_days"] or week["rain_mm"] >= 140):
        add("weather", "Watch", "Weather desk", "Verify recent heat or rainfall signals", week)
    if s["hospital_readiness"]["status"] == "capacity review":
        add("hospital_capacity", "High Alert", "Hospital operations", "Confirm available beds",
            {"occupancy_pct": s["hospital_readiness"]["occupancy_pct"]})
    for key in s["resource_requirements"]["priorities"]:
        add("resource_shortage", "High Alert", "Logistics", f"Review {key} replenishment options",
            {"shortage": s["resource_requirements"]["shortages"][key]})
    for warning in s["dataset_summary"]["warnings"]:
        add("data_quality", "Watch", "Data team", "Verify source reports", warning)
    items.sort(key=lambda a: list(TIMELINES).index(a["priority"]))
    return {"preventive_actions": items}


def alerts(s):
    output = []
    for item in s["preventive_actions"]:
        if item["priority"] != "Normal":
            output.append(dict(id=f"{s['district'][:3].upper()}-{s['options'].mode}-{len(output)+1:02}", category=item["category"],
                               priority=item["priority"], description=item["action"], evidence=item["evidence"],
                               status="pending", department=item["responsible_department"],
                               review_within=item["review_within"], human_approval_required=True))
    return {"alerts": output}


def applied_overrides(options):
    defaults = {"heavy_rainfall": "extra_rain_mm", "heatwave": "heatwave_c",
                "disease_surge": "case_multiplier", "hospital_shortage": "remaining_fraction"}
    if options.mode in defaults:
        name = defaults[options.mode]
        return {name: getattr(options, name)}
    fields = options.model_dump(exclude_unset=True, exclude_none=True, exclude={"mode"})
    if "case_count" in fields:
        fields["disease"] = options.disease
    return fields


def coordinator(s):
    scores = {k: {"score": v["score"], "band": v["band"]} for k, v in s["risk_scores"].items()}
    ranked = [key for key in scores if scores[key]["score"] is not None]
    headline = "No index available"
    if ranked:
        top = max(ranked, key=lambda key: scores[key]["score"])
        headline = f"Highest index: {top.replace('_',' ')} {scores[top]['score']}/100 ({scores[top]['band']})"
    needs = s["resource_requirements"]
    shortage = "Capacity comparison unavailable" if needs["shortages"] is None else f"{len(needs['priorities'])} resource categories below projected need"
    summary = s["dataset_summary"]
    weather_path, case_path, stock_path = source_paths(s["district"])
    report = dict(
        executive_summary=f"{s['district']} demo, {summary['valid_records']} daily records through {summary['date_range'][1]}. {headline}. {shortage}. {len(s['alerts'])} internal alerts generated.",
        district=s["district"], mode=s["options"].mode, simulated=True, risk_summary=scores,
        shortages=needs["shortages"], latest_week=s["weather_analysis"]["last_seven_days"],
        next_steps=[item["action"] for item in s["preventive_actions"][:3]],
        data_sources={"original_csv": {"file": weather_path.name, "source": summary["source"],
                                      "fields": summary["available_columns"]},
                      "live_weather_api": f"Separate forecast via /api/v1/weather/{s['district'].lower()}?mode=live",
                      "supplementary_simulated": {case_path.name: "weekly case counts by condition",
                                                   stock_path.name: "beds, staff, medicine units and kits"},
                      "scenario_overrides": applied_overrides(s["options"]),
                      "calculated": ["weather metrics", "trends", "indices", "anomalies", "readiness", "demand", "shortages", "actions", "alerts"]},
        limitations=["Synthetic demonstration. Indices are unvalidated and do not represent probabilities.",
                     "District aggregates only. Case trends drive demand. Weather changes alone affect indices and actions.",
                     "Generic supply units and constant occupancy assumptions. Authorized human review required."] + summary["warnings"],
        disease_source="supplementary simulated weekly reports", case_week_ending=summary["date_range"][1],
        case_history=s["cases"], dataset_summary=summary, weather_analysis=s["weather_analysis"], disease_analysis=s["disease_analysis"],
        risk_scores=s["risk_scores"], anomalies=s["anomalies"], geographic_analysis=s["geographic_analysis"],
        hospital_readiness=s["hospital_readiness"], demand_forecast=s["demand_forecast"],
        resource_requirements=needs, preventive_actions=s["preventive_actions"], alerts=s["alerts"])
    if "storage" in summary:
        report["data_sources"]["storage"] = summary["storage"]
        report["data_sources"]["tables"] = summary["tables"]
    return {"final_report": report}


# Every tuple contains an executable function, its input source and an output summary.
NODES = {
    "dataset_extraction": (extract, "Weather, case and hospital inputs", "Validate daily records and apply in-memory scenarios", lambda x: x["dataset_summary"]["valid_records"]),
    "weather_intelligence": (weather, "Cleaned weather", "Summarize weather and hot streaks", lambda x: x["weather_analysis"]["last_seven_days"]),
    "disease_surveillance": (surveillance, "Weekly simulated cases", "Compare case reports", lambda x: {k:v["current"] for k,v in x["disease_analysis"].items()}),
    "hospital_check": (readiness, "Simulated facilities", "Check bed occupancy and stock", lambda x: x["hospital_readiness"]["status"]),
    "anomaly_detection": (anomalies, "Validated records", "Flag unusual changes and data gaps", lambda x: len(x["anomalies"]["findings"])),
    "disease_risk": (risk, "Weather and cases", "Weight normalized indicators", lambda x: {k:v["score"] for k,v in x["risk_scores"].items()}),
    "geospatial": (geography, "District and risk bands", "Locate risk at district level", lambda x: x["geographic_analysis"]["level"]),
    "demand_projection": (forecast, "Case trends", "Estimate visits and admissions", lambda x: x["demand_forecast"].get("clinic_visits")),
    "resource_review": (resources, "Demand and stock", "Rank projected deficits", lambda x: x["resource_requirements"]["shortages"]),
    "action_planning": (actions, "Risk, quality and capacity", "Prepare review checklist", lambda x: len(x["preventive_actions"])),
    "alert_generation": (alerts, "Review checklist", "Create internal alerts", lambda x: len(x["alerts"])),
    "coordinator": (coordinator, "All completed analyses", "Compile district report", lambda x: x["final_report"]["executive_summary"]),
}


class NodeFailure(Exception):
    pass


def instrument(name):
    function, source, _, summarize = NODES[name]

    def run(state):
        started = perf_counter()
        entry = dict(node=name, input_source=source, started_at=datetime.now(timezone.utc).isoformat(),
                     implementation="deterministic Python", status="completed", data_status="simulated", error=None)
        try:
            output = function(state)
            entry["output_summary"] = summarize(output)
            if output.get("dataset_summary", state.get("dataset_summary", {})).get("warnings"):
                entry["data_status"] = "limited / simulated"
            if entry["output_summary"] in (None, "unavailable"):
                entry["data_status"] = "unavailable"
        except Exception as exc:
            message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            entry.update(status="failed", error=message, output_summary=None)
            raise NodeFailure(state.get("trace", []) + [entry]) from exc
        finally:
            entry["duration_ms"] = round((perf_counter() - started) * 1000, 4)
        return {**output, "trace": [entry]}
    return run


def build():
    graph = StateGraph(State)
    for name in NODES:
        graph.add_node(name, instrument(name))
    graph.add_edge(START, "dataset_extraction")
    parallel = ["weather_intelligence", "disease_surveillance", "hospital_check", "anomaly_detection"]
    for name in parallel:
        graph.add_edge("dataset_extraction", name)
    graph.add_edge(parallel, "disease_risk")
    for name in ["geospatial", "demand_projection"]:
        graph.add_edge("disease_risk", name)
    graph.add_edge(["geospatial", "demand_projection"], "resource_review")
    graph.add_edge("resource_review", "action_planning")
    graph.add_edge("action_planning", "alert_generation")
    graph.add_edge("alert_generation", "coordinator")
    graph.add_edge("coordinator", END)
    return graph.compile()


GRAPH = build()


def execute(options, baseline=None, district="Guntur"):
    if baseline is not None:
        district = baseline["district"]
    inputs = {"district": district, "options": options}
    if baseline:
        inputs["snapshot"] = {key: baseline[key] for key in ("dataset_summary", "cleaned_data", "cases", "inventory")}
    state = GRAPH.invoke(inputs)
    state["final_report"]["execution"] = sorted(state["trace"], key=lambda item: item["started_at"])
    state["final_report"]["completed_at"] = datetime.now(timezone.utc).isoformat()
    return state


def comparison(original, updated):
    def snapshot(state):
        return dict(week=state["weather_analysis"]["last_seven_days"],
                    weekly_cases={k:v[-1] for k,v in state["cases"].items()}, inventory=state["inventory"],
                    risk=state["final_report"]["risk_summary"], requirements=state["demand_forecast"]["required"],
                    shortages=state["resource_requirements"]["shortages"])

    before, after = snapshot(original), snapshot(updated)
    deltas = {}
    for group in ["requirements", "shortages"]:
        deltas[group] = None
        if before[group] and after[group]:
            deltas[group] = {k: after[group][k] - before[group][k] for k in RESOURCES}
    deltas["risk_points"] = {key: round(value["score"] - before["risk"][key]["score"], 2)
                             for key, value in after["risk"].items()
                             if value["score"] is not None and before["risk"][key]["score"] is not None}
    explanation = []
    if updated["changed_days"]:
        explanation.append("Weather changed in the latest week. Scores use the updated rainfall, humidity, warmth and hot-day factors.")
    if before["weekly_cases"] != after["weekly_cases"]:
        explanation.append("Latest cases changed. This recalculates case growth, deviation from history, visits and supplies.")
    if before["inventory"] != after["inventory"]:
        explanation.append("Stock changed. Shortages compare the same demand formula with the new capacity.")
    return dict(original=before, simulated=after, changes=deltas,
                changed_weather=updated["changed_days"], explanation=explanation or ["Inputs match the baseline."])
