"""Weather intelligence for ArogyaWatch AI. All timestamps use India local time."""
import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Depends
import auth
import database
from fastapi.exceptions import RequestValidationError

from health_api import TAGS, router, inputs, weather, validation_error

from guntur_data import District, POINTS, ROOT
from fastapi.staticfiles import StaticFiles

CURRENT = ["temperature_2m", "relative_humidity_2m", "rain"]
DAILY = ["temperature_2m_min", "temperature_2m_max", "rain_sum"]
SAMPLES = {} if database.settings.cloud else json.loads(Path(__file__).with_name("samples.json").read_text())
production = database.settings.environment == "production"
app = FastAPI(lifespan=database.lifespan, openapi_url=None if production else "/openapi.json",
              dependencies=[Depends(auth.require_user)], title="ArogyaWatch AI | District Health Intelligence", openapi_tags=[{"name": tag} for tag in TAGS],
              description="Choose a district in Multi-Agent Analysis. Compare scenarios, reopen saved reports, and record internal alert reviews. All district health examples use simulated records and require human review.")
auth.configure(app)


def sample(district):
    row = database.sample(district) if database.settings.cloud else SAMPLES[district]
    temp = row["temperature_c"]
    dates = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(7)]
    return {"current": dict(zip(CURRENT, [temp, row["humidity_pct"], row["rain_mm"]]),
                            time=dates[0] + "T12:00"),
            "daily": {"time": dates, DAILY[0]: [temp - 8] * 7,
                      DAILY[1]: [temp + delta for delta in (0, 1, 2, 1, 0, -1, 0)],
                      DAILY[2]: row["daily_rain_mm"]}}


def fetch(district):
    lat, lon = POINTS[district]
    response = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=5,
                         params={"latitude": lat, "longitude": lon, "forecast_days": 7,
                                 "timezone": "Asia/Kolkata", "current": ",".join(CURRENT),
                                 "daily": ",".join(DAILY)})
    response.raise_for_status()
    return response.json()


def summarize(payload, cold, hot):
    def flags(low, high):
        return {"extreme_cold": low <= cold, "extreme_heat": high >= hot}

    current = payload["current"]
    temp, humidity, rain = [current[key] for key in CURRENT]
    daily = payload["daily"]
    if any(len(daily[key]) != 7 for key in ["time", *DAILY]):
        raise ValueError("Incomplete week")
    # A seven-day total requires seven distinct, consecutive calendar dates.
    start = date.fromisoformat(daily["time"][0])
    expected_dates = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    if daily["time"] != expected_dates:
        raise ValueError("Forecast dates must cover seven consecutive days")
    days = []
    for day, low, high, amount in zip(daily["time"], *(daily[k] for k in DAILY)):
        if not all(math.isfinite(x) for x in (low, high, amount)) or low > high or amount < 0:
            raise ValueError("Invalid forecast")
        days.append(dict(date=day, min_c=low, max_c=high, rain_mm=amount, **flags(low, high)))
    if not all(math.isfinite(x) for x in (temp, humidity, rain)) or not 0 <= humidity <= 100 or rain < 0:
        raise ValueError("Invalid current conditions")
    return {"current": dict(time=current["time"], temperature_c=temp, humidity_pct=humidity,
                            rain_mm=rain, **flags(temp, temp)),
            "forecast": {"rain_mm": round(sum(day["rain_mm"] for day in days), 2), "days": days}}


@app.get("/weather/{district}", tags=[TAGS[2]], summary="Get current conditions and seven-day rainfall")
def get_weather(district: District, mode: Literal["live", "simulated"] = "live",
                cold_c: float = 10, hot_c: float = 40):
    """Live requests use Open-Meteo with a labelled sample fallback. Simulated uses a fixed week. Cold flags apply at or below cold_c, heat flags at or above hot_c, in Celsius."""
    if not math.isfinite(cold_c) or not math.isfinite(hot_c) or cold_c >= hot_c:
        raise HTTPException(422, "Use finite thresholds with cold_c below hot_c")
    source = mode
    reason = None
    try:
        payload = fetch(district) if mode == "live" else sample(district)
        result = summarize(payload, cold_c, hot_c)
    except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
        source = "simulated"
        reason = "Open-Meteo unavailable or response incomplete"
        result = summarize(sample(district), cold_c, hot_c)
    return {"district": district, "coordinates": POINTS[district], "source": source,
            "provider": "Open-Meteo" if source == "live" else "ArogyaWatch sample dataset",
            "fallback_reason": reason, "timezone": "Asia/Kolkata",
            "prototype_thresholds_c": {"cold": cold_c, "hot": hot_c}, **result}


def weather_node(state):
    """LangGraph partial update. Input district is required."""
    return get_weather(state["district"], state.get("mode", "live"),
                       state.get("cold_c", 10), state.get("hot_c", 40))



@app.get("/datasets", tags=[TAGS[1]], summary="View all 250 simulated daily sample rows")
def datasets():
    """50 daily sample rows per district, with fixed prototype thresholds."""
    rows = (database.daily_rows() if database.settings.cloud else
            json.loads(Path(__file__).with_name("district_datasets.json").read_text()))
    return {"source": "simulated", "state": "Andhra Pradesh",
            "total_rows": len(rows), "rows_per_district": 50, "rows": rows}


@app.get("/datasets/{district}", tags=[TAGS[1]], summary="View 50 simulated rows for a district")
def district_dataset(district: District):
    rows = (database.daily_rows(district) if database.settings.cloud else
            [row for row in datasets()["rows"] if row["district"] == district])
    return {"source": "simulated", "district": district, "total_rows": len(rows), "rows": rows}


app.add_exception_handler(RequestValidationError, validation_error)
app.include_router(router)
app.mount("/assets", StaticFiles(directory=ROOT / "assets"), name="assets")


@app.get("/api/v1/weather/{district}", tags=[TAGS[2]], summary="Analyze district weather or request the live forecast")
def district_weather(district: District, mode: Literal["dataset", "live"] = Query("dataset", description="Dataset history or Open-Meteo forecast")):
    """Dataset summarizes the recorded period. Live returns current conditions and seven forecast days."""
    if mode == "live":
        return get_weather(district)
    return weather(inputs(district))
