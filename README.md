# ArogyaWatch AI | District Health Intelligence

[Dashboard](http://127.0.0.1:8073/demo) · [Swagger UI](http://127.0.0.1:8073/docs) · [Mentor walkthrough](DEMO_GUIDE.md)

Run one local FastAPI and LangGraph app for **Guntur, Krishna, Visakhapatnam, Kurnool and Nellore**. Select a district on the map, inspect a score, run a scenario, reopen its saved report and review individual alerts.

All case counts, facilities, stock and historical weather inputs are simulated. The indicators and demand assumptions are editable demonstration rules without clinical validation. Live Open-Meteo weather is an optional, separate forecast.

## Two ways to run

Open [the interactive Supabase walkthrough](SUPABASE_WALKTHROUGH.html) in your browser after cloning. It uses port 8074 for staging so the local demo on 8073 can stay open. The detailed setup guide below uses 8073 for a single server. Match the port to AROGYA_ORIGIN.

- **Local demo** runs immediately without credentials. Reports and review decisions stay in SQLite on this computer.
- **Supabase staging** uses a private PostgreSQL schema, a Supabase Auth account and an administrator-assigned role. Follow the [setup guide](SUPABASE_SETUP.md) for the migration, 305 sample rows and the Guntur acceptance test. Production mode disables Swagger and requires an HTTPS origin.

## Run from VS Code on Windows

Open the folder containing weather.py and requirements.txt in VS Code. In Terminal → New Terminal, use PowerShell. On a fresh clone with Python 3.13 and uv installed, run these commands.

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
.\.venv\Scripts\python.exe run_tests.py
.\.venv\Scripts\python.exe -m uvicorn weather:app --host 127.0.0.1 --port 8073
```

The existing laptop project already has a configured .venv. Skip the first command there. If using the Python launcher without uv on a fresh Windows clone, replace the first two commands with these.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

Select .venv through **Python: Select Interpreter** in VS Code. Keep the server running while presenting. Use Ctrl+C in its terminal to stop a foreground instance. If another instance already serves /health on port 8073, use that running demo or choose another port and adjust the URLs. The HTML uses relative API paths. It works offline once packages are installed. Swagger UI loads its browser assets from a CDN.

## Use the application

1. Choose a marker or use the district dropdown. Change map layers to compare each district's highest index, recent rainfall or free beds. The selected marker reflects the currently open report. Other markers show baseline values from page load.
2. **Run analysis** reads the district inputs and runs the graph. Select any disease to see its score calculation. Expand the data checks and LangGraph execution panels for details.
3. Choose **Simulate** to change the last weather week, latest case report or hospital inventory. Each simulation starts from fresh baseline inputs. Arrows compare the original and simulated values.
4. **Saved reports** lists distinct outputs from the active database. Filter by district and open a snapshot. Download its JSON or use Print report to print or save a PDF from your browser.
5. **Review alerts** on a report shows just its alerts. **Alert review** in the header covers all saved reports. Check the district, scenario, evidence and department. In the local demo enter your name and an optional note. In Supabase mode sign in as a reviewer. Choose approve or dismiss for the simulated alert. These internal decisions do not send notifications or trigger real-world action.

## Local data and persistence

- Each district has a 50-row weather CSV named `<district>_50_rows.csv`, a seven-week case series in `data/simulated_<district>_cases.csv` and two fictional facilities in `data/simulated_<district>_hospitals.csv`. All are aligned to July 20, 2026. The demos use Asia/Kolkata for display.
- Weather columns are row_id, state, district, source, date, temperature_c, humidity_pct, rain_mm, extreme_heat, extreme_cold, hot_threshold_c and cold_threshold_c. Weekly case data covers dengue, malaria, chikungunya, waterborne disease and heat illness. Facility snapshots include capacity, occupied beds, staff, diagnostic kits and generic medicine units.
- `reports.py` creates `data/arogyawatch.sqlite3` automatically. Reports and their alerts are saved together in a transaction. Identical results reuse the original snapshot and decisions. Request timing is measured on every run. Reopening a snapshot shows its original execution timings. Run analysis again after changing a CSV.
- Each decision is final and scoped to a report ID and alert ID. A repeat of the same decision is safe. A conflicting decision returns HTTP 409. Reviewer names are self-entered. This is a local, single-computer demonstration with no account authentication.
- The database and virtual environment are excluded from Git. A new clone starts with an empty history. Keep the source, tests, assets, data CSVs, region.json, sample JSON files and requirements.txt together.
- `data/region.json` contains simplified [Natural Earth state outlines](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-1-states-provinces/). The markers use the project's representative city coordinates, including Machilipatnam for Krishna. Risk is calculated for a district as a whole. Map geometry and scripts run locally.

## Request flow

Uvicorn loads the FastAPI app in `weather.py`. Both the dashboard and Swagger call the same route handlers in `health_api.py`. The Scenario model in `guntur_data.py` validates request fields. LangGraph in `health_graph.py` passes shared state to the twelve Python nodes. Numerical rules live in `indicators.py`. The dashboard renders the returned JSON with `demo.html` and the files in `assets/`.

1. Data extraction loads three local CSVs or three PostgreSQL tables into Pandas, sorts by date, checks required fields and measurement limits, keeps the first valid row per day and flags gaps. Missing case reports remain unknown.
2. Weather, surveillance, readiness and anomaly checks run as four parallel LangGraph branches. Each writes its own state key. A list reducer collects timing records.
3. The risk node waits for those four branches. It calculates five indices from the latest complete weather week and available case indicators.
4. Geographic scope and demand run in parallel. District is the smallest supported location because there are no village identifiers. Demand uses reported cases.
5. Resource review waits for both branches and compares stock with estimated requirements. Action planning creates departmental review tasks. Alert generation marks them pending. The coordinator combines the results. These are twelve Python nodes with measured execution times. No LLM, patient information, messages or dispatches are involved.

Use GET /api/v1/agents for the registered responsibilities and the execution array in the POST response for actual status, durations and summaries. The standalone dataset, preview, weather, diseases and hospitals routes expose source details. GET /health checks registration and file presence. A full analysis validates file contents.

## How a database request works

```text
Dashboard or Swagger
  → FastAPI in weather.py and health_api.py
  → auth.py checks the session and the assigned role
  → guntur_data.py reads a district through database.py or local files
  → health_graph.py runs the twelve steps using indicators.py
  → reports.py saves the report and alerts in a single transaction
  → FastAPI returns JSON to the browser
```

In Supabase mode, the browser talks to FastAPI. The backend checks the token with Supabase Auth, then reads the active account from the members table. Only the backend knows the database password. Both roles see the shared workspace. A reviewer can record a final decision, which is linked to their account UUID and time. The laptop demo uses a typed name. Neither mode sends alerts externally.

| File | What it does |
| --- | --- |
| `database.py` | Reads settings, checks the project connection, pools PostgreSQL connections and reads consistent snapshots |
| `auth.py` | Handles sign-in, sign-out, cookies, bearer authentication and account checks |
| `supabase/migrations/001_arogyawatch.sql` | Creates tables, access rules, constraints and indexes |
| `build_seed.py` and `supabase/seed.sql` | Turn the project's existing samples into repeatable SQL inserts |
| `supabase/verify.sql` | Checks per-district record counts in the SQL editor |
| `create_demo_reports.py` | Generates five initial baseline reports in a configured Supabase database |
| `run_tests.py` | Runs the local tests without using your cloud settings |
| `check_postgres.py` | Starts a disposable local PostgreSQL instance and tests the data, reports and access rules with simulated Auth identities |
| `Dockerfile` and `.github/workflows/tests.yml` | Define the deployment image and automated repository checks |

### Optional local PostgreSQL check

Create the app's .venv first. Use a separate Python 3.12 environment for the temporary PostgreSQL test tool. On Windows with uv, run the following from the project folder. This test needs no Supabase credentials.

```powershell
uv run --no-project --python 3.12 --with pgserver==0.1.4 python check_postgres.py
```

### Put the project on GitHub

Use the contents of the supplied ZIP as the repository root. Keep hidden files, especially .gitignore, .env.example and .github. Run `git init`, `git add .` and `git status` in that folder. Confirm no private settings, databases, certificates or virtual environments appear. Commit the sources, add your repository remote and push. In VS Code on another machine choose **Git: Clone**, open the cloned folder and repeat the installation steps. Each machine needs its own secret configuration only if using Supabase.

## API reference

Replace `{district}` with any supported name. The API accepts lowercase URLs such as /api/v1/analyze/guntur. FastAPI serves /docs and /openapi.json locally and in staging.

| Request | Result |
| --- | --- |
| GET /api/v1/overview | Baseline map values for five locations without adding review items |
| GET /api/v1/dataset/{district} and /preview | Schema, counts, validation and a short sample |
| GET /api/v1/weather/{district} | Dataset summary by default, or current weather and 7-day forecast with ?mode=live |
| GET /api/v1/diseases/{district} and /api/v1/hospitals/{district} | Case history and facility totals |
| POST /api/v1/analyze/{district} | Use {} to run the baseline and save its report |
| POST /api/v1/simulate/{district} | Run a scenario with baseline comparison and save its report |
| GET /api/v1/report/{district} | Latest saved baseline or a new one on first use |
| GET /api/v1/reports and /api/v1/reports/{report_id} | History with optional district filter, or one saved snapshot |
| GET /api/v1/alerts | Filter by district and status, including pending, approved or dismissed |
| POST /api/v1/reports/{report_id}/alerts/{alert_id}/review | Submit status, reviewer and optional note. Use a report and alert ID from the queue. |

The legacy /weather/{district} endpoint keeps its forecast.rain_mm contract and uses samples.json for sample or fallback forecasts. Check source and fallback_reason. The /datasets routes continue to read district_datasets.json. The health analysis uses the historical CSV period. [Open-Meteo](https://open-meteo.com/en/docs) provides the optional separate live weather forecast.

## How to explain a score

Each factor is limited to the range 0 to 1. Weekly rainfall is divided by 140 mm. Humidity uses (weekly mean − 40) / 50, warmth uses (weekly mean − 25) / 20 and hot days use the count at or above 40°C divided by seven. Growth compares the last two weekly counts. Above-history compares the latest count with the mean of earlier available weeks. A doubling gives one for either growth factor. Zero or missing denominators give an unavailable factor.

Each condition uses its own weights in indicators.py. For example, waterborne uses 45 points for rainfall, 5 for humidity, 30 for growth and 20 for excess above history. The score sums the factor contributions. Missing factors are excluded and remaining weights are rescaled. available_weight_pct measures input coverage. A missing latest case count makes the demand and shortage estimates unavailable. Watch starts at 30, High Alert at 60 and Critical at 80. Lower scores are Normal. These settings are illustrative and have no clinical validation.

The anomaly check compares each consecutive day with the preceding seven daily values. A reading above their mean plus two population standard deviations is flagged. Case growth of at least 50% or a rise from zero is flagged separately.

Projected cases equal the latest count plus half its difference from the three-week mean, floored at zero. With insufficient history the scenario uses the latest count. Visits use 1.2 per projected case, admissions use 12% of visits, simultaneous beds use three days of occupancy over seven days, kits use 0.5 per visit and generic units use one per visit. Counts round up. The projected gap is the positive difference between required and available units. Priorities sort by the fraction of demand unmet. These are editable hackathon assumptions.

## Scenario controls

POST /api/v1/simulate/guntur provides selectable examples. Use the fields relevant to the chosen mode.

| Mode | Effect |
| --- | --- |
| dataset | Compare the unmodified inputs with themselves |
| heavy_rainfall | Add extra_rain_mm per day for the final week, default 35 |
| heatwave | Raise daily temperatures to at least heatwave_c for the final week, default 45 |
| disease_surge | Multiply the most recent weekly counts by case_multiplier, default 3 |
| hospital_shortage | Retain remaining_fraction of free beds, kits and stock, default 0.05 |
| custom | Set any subset of temperature_c, humidity_pct, rain_mm, disease, case_count, available_beds and medicine_units. Weather edits apply to each of the last seven days. Set disease to choose the latest weekly count to replace, default dengue. |

Read comparison.original, comparison.simulated, comparison.changes and comparison.explanation. Every run uses a copy. No scenario writes back to source files.
