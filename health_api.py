"""FastAPI routes for district reports, scenarios and alert reviews."""
from typing import Annotated, Literal

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse

from pydantic import BaseModel, ConfigDict, Field

import database
import reports
from guntur_data import ROOT, POINTS, District, Scenario, load_inputs, source_paths
from health_graph import (execute, comparison, NodeFailure, NODES, weather, surveillance, readiness)

TAGS = ["System Health", "Dataset Intelligence", "Weather Intelligence", "Disease Surveillance",
        "Hospital Readiness", "Multi-Agent Analysis", "Scenario Simulation", "Health Intelligence Reports",
        "Alert Review"]
router = APIRouter()
EXAMPLES = {
    "rain": ("Heavy rain • add 35 mm per day for seven days", {"mode": "heavy_rainfall"}),
    "heat": ("Heatwave • set a minimum of 45°C for seven days", {"mode": "heatwave"}),
    "cases": ("Disease surge • triple latest case counts", {"mode": "disease_surge"}),
    "stock": ("Hospital shortage • retain 5% of available beds and supplies", {"mode": "hospital_shortage"}),
    "custom": ("Custom • choose only the values to change",
               {"mode": "custom", "temperature_c": 42, "humidity_pct": 80, "rain_mm": 25,
                "disease": "dengue", "case_count": 60, "available_beds": 4, "medicine_units": 20}),
    "baseline": ("Dataset • compare unchanged inputs", {"mode": "dataset"}),
}


def inputs(district):
    try:
        return load_inputs(district)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, f"{district} input unavailable: {type(exc).__name__}") from exc


def run_analysis(district, options, compare=False):
    try:
        base = execute(Scenario(), district=district)
        if options.mode == "dataset":
            result = reports.save(base["final_report"])
            if compare:
                result["comparison"] = comparison(base, base)
            return result
        changed = execute(options, base)
        report = changed["final_report"]
        result = {key: report[key] for key in ("executive_summary", "mode", "district", "risk_summary")}
        result["comparison"] = comparison(base, changed)
        result.update(report)
        return reports.save(result)
    except NodeFailure as exc:
        trace = exc.args[0]
        code = 422 if trace[-1]["error"] in ("Available beds exceed total district capacity",
                                             "Hospital scenario requires a valid capacity snapshot") else 503
        raise HTTPException(code, {"message": "Analysis stopped", "execution": trace}) from exc


@router.get("/", tags=[TAGS[0]], summary="About the district dashboard")
def info():
    return {"title": "ArogyaWatch AI | District Health Intelligence", "districts": list(POINTS),
            "dashboard": "/demo", "swagger": "/docs" if database.settings.environment != "production" else None, "analysis": "POST /api/v1/analyze/{district}",
            "inputs": "simulated", "storage": "Supabase PostgreSQL" if database.settings.cloud else "local SQLite"}


@router.get("/ready", tags=[TAGS[0]], summary="Return HTTP 503 when the database or samples are missing")
def ready():
    status = health()
    if status["status"] != "ready":
        raise HTTPException(503, "Storage or sample data incomplete")
    return {"status": "ready"}


@router.get("/health", tags=[TAGS[0]], summary="Check the server, graph, database and district datasets")
def health():
    if database.settings.cloud:
        complete = database.check_seed(POINTS) and (ROOT / "data/region.json").is_file()
        return {"status": "ready" if complete else "limited", "registered_nodes": len(NODES),
                "database": "Supabase PostgreSQL", "engine": "LangGraph", "inputs": "simulated"}
    files = {f.name: f.is_file() for name in POINTS for f in source_paths(name)}
    files["region.json"] = (ROOT / "data/region.json").is_file()
    with reports.connection() as db:
        db.execute("SELECT id FROM reports LIMIT 1")
    return {"status": "ready" if all(files.values()) else "limited", "files": files,
            "registered_nodes": len(NODES), "engine": "LangGraph", "llm_required": False,
            "database": "ready", "open_meteo": "optional, connectivity checked only on request"}


@router.get("/api/v1/overview", tags=[TAGS[1]], summary="Compare district baselines on the map")
def overview():
    """Run current district baselines for map markers without creating review records."""
    districts = []
    for district, point in POINTS.items():
        item = {"district": district, "coordinates": point}
        try:
            report = execute(Scenario(), district=district)["final_report"]
            item.update(risk=report["risk_summary"], week=report["latest_week"],
                        available_beds=report["hospital_readiness"].get("available_beds"),
                        records=report["dataset_summary"]["valid_records"])
        except NodeFailure:
            item["error"] = "Check the district inputs"
        districts.append(item)
    return {"districts": districts, "source": "simulated", "locations": "representative city points"}


@router.get("/api/v1/dataset/{district}", tags=[TAGS[1]], summary="Check dates, columns and data quality",
            response_description="Source row counts, inferred types and validation warnings")
def dataset(district: District):
    return inputs(district)["dataset_summary"]


@router.get("/api/v1/dataset/{district}/preview", tags=[TAGS[1]], summary="Preview the first clean daily rows")
def preview(district: District, limit: int = Query(5, ge=1, le=10)):
    return {"file": source_paths(district)[0].name, "records": inputs(district)["cleaned_data"][:limit]}


@router.get("/api/v1/diseases/{district}", tags=[TAGS[3]], summary="Compare simulated weekly case reports")
def disease_data(district: District):
    state = inputs(district)
    return {"district": district, "source": source_paths(district)[1].name, "week_ending": state["dataset_summary"]["date_range"][1],
            "weekly_counts_oldest_first": state["cases"], **surveillance(state)}


@router.get("/api/v1/hospitals/{district}", tags=[TAGS[4]], summary="Inspect simulated district beds, staff and stock")
def hospital_data(district: District):
    state = inputs(district)
    return {"district": district, "source": source_paths(district)[2].name, "as_of": state["dataset_summary"]["date_range"][1], **readiness(state)}


@router.get("/api/v1/agents", tags=[TAGS[5]], summary="Meet the twelve registered LangGraph nodes")
def agents():
    return [{"name": key, "responsibility": spec[2], "input_source": spec[1],
             "implementation": "deterministic Python"} for key, spec in NODES.items()]


@router.post("/api/v1/analyze/{district}", tags=[TAGS[5]], summary="Run all twelve nodes and save the report",
             response_description="Executive summary, indices, demand, alerts, source details and measured execution trace")
def analyze(district: District, options: Annotated[Scenario, Body(openapi_examples={
        "default": {"summary": "Analyze the original dataset", "value": {"mode":"dataset"}},
        "empty": {"summary": "Use defaults", "value": {}}})] = Scenario()):
    """Execute with {} to load district inputs. Scores are demonstration indices from 0 to 100.
    Alerts require human review. No messages are sent."""
    return run_analysis(district, options)


@router.post("/api/v1/simulate/{district}", tags=[TAGS[6]], summary="Compare a scenario with the same original inputs",
             response_description="Original and simulated values, score changes, supply gaps and updated report")
def scenarios(district: District, options: Annotated[Scenario, Body(openapi_examples={
        key: {"summary": label, "value": body} for key, (label, body) in EXAMPLES.items()})]):
    """Choose an example. Weather edits affect the last seven dates, case edits affect the last week,
    and stock edits affect the district snapshot. Each run starts from the original data."""
    return run_analysis(district, options, compare=True)


@router.get("/api/v1/report/{district}", tags=[TAGS[7]], summary="Read the latest baseline report")
def report(district: District):
    """Return the latest saved baseline or compute it on the first visit."""
    return reports.load(district=district) or run_analysis(district, Scenario())


@router.get("/api/v1/reports", tags=[TAGS[7]], summary="List saved analyses and simulations")
def history(district: District | None = None):
    return reports.history(district)


@router.get("/api/v1/reports/{report_id}", tags=[TAGS[7]], summary="Open a saved snapshot and its review decisions")
def saved_report(report_id: str):
    result = reports.load(report_id=report_id)
    if result is None:
        raise HTTPException(404, "Saved report not found")
    return result


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["approved", "dismissed"]
    reviewer: str | None = Field(None, min_length=1, max_length=80, description="Required locally. In Supabase mode your verified name is used.")
    note: str = Field(default="", max_length=500)


@router.get("/api/v1/alerts", tags=[TAGS[8]], summary="Filter the internal review queue")
def review_queue(district: District | None = None,
                 status: Literal["pending", "approved", "dismissed"] | None = None):
    return reports.queue(district, status)


@router.post("/api/v1/reports/{report_id}/alerts/{alert_id}/review", tags=[TAGS[8]],
             summary="Record a human decision on one saved alert")
def review_alert(request: Request, report_id: str, alert_id: str, decision: Review):
    """Internal record only. A decision is final. Repeating an identical submission is safe."""
    actor = request.state.user
    if database.settings.cloud:
        if actor["role"] != "reviewer":
            raise HTTPException(403, "Reviewer access required.")
        decision = decision.model_copy(update={"reviewer": actor["display_name"]})
    elif not decision.reviewer:
        raise HTTPException(422, "Enter a reviewer name for the local demo.")
    try:
        result = reports.decide(report_id, alert_id, decision, actor["user_id"])
    except reports.ReviewConflict as exc:
        raise HTTPException(409, "Already reviewed. Refresh to see the recorded decision.") from exc
    if result is None:
        raise HTTPException(404, "Unknown report or alert")
    return result


async def validation_error(request: Request, exc: RequestValidationError):
    # Invalid inputs can contain non-finite numbers that cannot be encoded as JSON.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(issue["loc"]), "msg": issue["msg"], "type": issue["type"]} for issue in exc.errors()]})



@router.get("/demo", include_in_schema=False)
def demo():
    return FileResponse(ROOT / "demo.html")


@router.get("/map/region.json", include_in_schema=False)
def regional_map():
    return FileResponse(ROOT / "data/region.json")
