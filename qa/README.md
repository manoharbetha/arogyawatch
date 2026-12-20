# Testing ArogyaWatch AI

## Follow a request

```mermaid
flowchart TD
    browser["Dashboard /demo or Swagger /docs"] --> api["FastAPI in weather.py"]
    api --> access["auth.py · session and membership in Supabase mode"]
    access --> forecast["GET /weather/Guntur"]
    forecast --> provider["Open-Meteo or labelled sample · forecast.rain_mm"]
    access --> routes["health_api.py · analyze or simulate"]
    routes --> input["1 · dataset_extraction"]
    sources["CSV files or private Supabase tables"] --> input
    input --> weather["2 · weather_intelligence"]
    input --> cases["3 · disease_surveillance"]
    input --> beds["4 · hospital_check"]
    input --> quality["5 · anomaly_detection"]
    weather & cases & beds & quality --> index["6 · disease_risk"]
    index --> map["7 · geospatial"]
    index --> demand["8 · demand_projection"]
    map & demand --> needs["9 · resource_review"]
    needs --> actions["10 · action_planning"]
    actions --> alerts["11 · alert_generation"]
    alerts --> result["12 · coordinator"]
    result --> store["reports.py · save report and alerts together"]
    store --> response["JSON · dashboard and saved reports"]
    response --> review["Human review · approve or dismiss"]
    review --> decision["Record decision in SQLite or Supabase PostgreSQL"]
```

- **Entry point.** Uvicorn imports `weather:app`. The dashboard in `demo.html` and `assets/` and Swagger use the same FastAPI routes. Production disables Swagger. In staging, sign in at `/demo` before using `/docs` in the same browser.
- **Weather.** `GET /weather/Guntur?mode=simulated` returns a fixed seven-day forecast totalling 10 mm. Live mode uses Open-Meteo and labels the sample fallback when the call fails or dates are invalid. Check `source` and `fallback_reason`. The cold and heat thresholds are inclusive, in °C.
- **Inputs.** `guntur_data.py` handles all five districts. Each has 50 daily weather rows, seven weeks of case counts and two hospital snapshots. `database.py` reads the cloud inputs in a consistent snapshot. Local mode reads files. The forecast and the historical health inputs are separate.
- **Graph.** `health_graph.py` registers deterministic Python functions in a LangGraph StateGraph. The four checks run in parallel. Risk waits for all four and uses weather and cases. Map and demand then run in parallel. Demand comes from cases. Resource review compares demand with stock. Actions and alerts go to a human. The coordinator assembles JSON. The `execution` field records each node and its duration.
- **Guntur.** Send `{}` to `POST /api/v1/analyze/Guntur`. Send `{"mode":"heavy_rainfall"}` to `POST /api/v1/simulate/Guntur` to run a baseline and a modified copy. Seven days × 35 mm adds 245 mm to 52 mm. The dengue index moves from 49.3 (Watch) to 65 (High Alert). The baseline is preserved.
- **Scoring.** `indicators.py` bounds each factor between 0 and 1 and computes a weighted score using the available factors. For baseline Guntur dengue the contributions are rain 9.286, humidity 10.8, warmth 5.6, case growth 8.75 and excess above case history 14.839. Heavy rainfall caps rain at 25 points. Bands start at 0, 30, 60 and 80 for Normal, Watch, High Alert and Critical. These are unvalidated demonstration scores, not disease probabilities.
- **Storage.** `reports.py` uses a stable report ID so equivalent reruns retain review decisions. The first final decision wins. A conflicting decision returns HTTP 409. The cloud app checks the reviewer role and verified display name. No outbound alerts are sent.

## Run tests from the project root

Use the app environment described in [the project README](../README.md). The following PowerShell commands assume Python 3.13 for the app, Python 3.12 for the disposable PostgreSQL launcher, and uv. Keep the load generator and results outside the repository.

```powershell
.\.venv\Scripts\python.exe -B run_tests.py
uv venv --python 3.13 ..\aw-load
uv pip install --python ..\aw-load\Scripts\python.exe locust==2.48.0
uv venv --python 3.12 ..\aw-postgres
uv pip install --python ..\aw-postgres\Scripts\python.exe pgserver==0.1.4
..\aw-postgres\Scripts\python.exe -B check_postgres.py
$load = @('--locust-python','../aw-load/Scripts/python.exe','--results','../aw-results')
.\.venv\Scripts\python.exe -B qa/run_load.py @load
..\aw-postgres\Scripts\python.exe -B qa/pg_load.py .venv/Scripts/python.exe @load
```

Use `--profiles 5x20` at the end of either load command for a short check. Choose a fresh results directory for each run to keep old CSV and HTML reports. The tests use a temporary loopback server, simulated forecasts and disposable storage. PostgreSQL runs the migration and seed, uses the restricted app role and substitutes a local identity for external Auth. No cloud credentials are needed.

## What the results mean

The default profiles use 1 user for 30 seconds, 5 for 45 seconds and 15 for 60 seconds, with up to 3 new users per second and 0.3–0.8 seconds between actions. Users cycle through saved baselines, weather, analysis, report history, alerts, district overview, simulations, hospitals and diseases. Each request checks HTTP status and response fields. The runner verifies that repeated writes keep exactly five district baselines and no duplicate district/scenario pairs.

Locust writes `*_stats.csv` and HTML per profile. Read the Aggregated row. The 95% column is the response time in milliseconds at or below which about 95% of requests finished. Measure the hosted service separately because local runs exclude external authentication and network latency. The slowest route in the original 15-user test was `GET /api/v1/overview`, which calculates all five district baselines sequentially.
