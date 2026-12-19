# Five-district demo in three minutes

Open the [dashboard](http://127.0.0.1:8073/demo) and the [Swagger UI](http://127.0.0.1:8073/docs) in separate tabs. All health data in this demo is simulated.

| Time | Demonstration |
| --- | --- |
| 0:00–0:30 | Click Guntur, then Run analysis. Point to 50 weather days, 52 mm in the last week and 31 free beds. Click dengue to explain its weighted 49.3 index. |
| 0:30–1:00 | Change the map to rainfall and click Krishna. Show 44 mm in the last week and the 71-point dengue index. The map uses representative locations. |
| 1:00–1:30 | Choose Simulate → Heavy rainfall → Run simulation. Adding 35 mm for seven days produces 289 mm. Dengue moves to 88.1. The change is a scenario calculation. |
| 1:30–2:00 | Open Saved reports, select the Krishna rainfall entry, then Review alerts. Show the evidence and responsible team. An authorized demo reviewer can approve or dismiss a test alert and leave a note. Decisions are final, local and recorded with a name and time. |
| 2:00–2:30 | Switch to Kurnool or Nellore to show independent district records. Expand LangGraph execution to show twelve measured steps. |
| 2:30–3:00 | In Swagger, expand POST /api/v1/analyze/{district}. Click Try it out, select Guntur, enter {}, and Execute. Show risk_scores and execution. The same FastAPI backend powers both screens. |

## Alternative Guntur-only walkthrough

For each district dropdown below, select Guntur. The paths show the resulting URLs.

Open [Swagger](http://127.0.0.1:8073/docs) on the presentation laptop. Expand each route, choose **Try it out**, then **Execute**. Read **Server response → Response body**. The example schema below it is documentation. A 200 means the request succeeded. A 422 points to an invalid input. A 503 means the necessary source or calculation failed.

## 0:00–0:30 | Show the input

In **Dataset Intelligence**, open GET /api/v1/dataset/guntur/preview. Show the date and source on a row. Then open GET /api/v1/dataset/guntur.

> We have 50 simulated weather days for Guntur, June 1 to July 20. We validate dates, ranges and duplicate days. Our other two files hold simulated weekly case counts and a hospital snapshot. This is a demonstration with no patient records.

## 0:30–1:15 | One request runs twelve steps

In **Multi-Agent Analysis**, open POST /api/v1/analyze/guntur. Leave {"mode":"dataset"} or enter {}. Execute. Start at executive_summary. Point to risk_summary, shortages and latest_week.

> We use 52 mm of rain from the last seven days and compare this week's cases with earlier reports. Dengue has the highest prototype index at 49.3 out of 100, in the Watch band. The score is a weighted index. It has no clinical validation and does not estimate anyone's chance of infection.

Scroll to demand_forecast and execution. The forecast estimates 135 visits, 17 admissions and 8 simultaneous beds. There are 31 beds available. Show one duration_ms and output_summary.

> LangGraph runs twelve deterministic Python steps. Four checks can run together after validation. The graph waits for their results before calculating scores. Every timing comes from this request. This works without an LLM key.

## 1:15–2:00 | Change one weather input

In **Scenario Simulation**, open POST /api/v1/simulate/guntur. Select **Heavy rain** from Examples or paste {"mode":"heavy_rainfall"}. Execute. Find comparison.original and comparison.simulated.

> We add 35 mm each day for seven days in memory. The weekly rain rises from 52 to 297 mm. The waterborne index moves from 34.0 Watch to 62.3 High Alert. Demand stays the same because the reported cases stayed the same.

## 2:00–2:40 | Show the capacity decision

Select **Hospital shortage** or paste {"mode":"hospital_shortage"}. Execute. Each simulation starts from the same baseline.

> Under this stress test we retain 5% of free beds and supplies, rounding down. One available bed against eight needed gives a shortfall of seven. We also lack 65 kits and 128 generic medicine units. The review list ranks gaps by the share of demand that is unmet. An authorized person must check every action. The app sends no notifications or orders.

## 2:40–3:00 | Show the baseline again

GET /api/v1/report/guntur returns the latest baseline. Confirm no shortages. The original files are unchanged. If asked about live weather, GET /api/v1/weather/guntur with mode live requests Open-Meteo separately. Check source and fallback_reason. The analysis uses the fixed CSV so all inputs cover the same period.

## Other questions

- Heatwave sets a 45°C floor for the last week. The heat index moves from 38.6 to 74.6.
- Disease surge triples the latest weekly counts. Dengue goes from 27 to 81 cases and total projected visits rise from 135 to 467.
- Custom accepts any subset of temperature_c, rain_mm, humidity_pct, case_count, disease, available_beds and medicine_units. The default disease for case_count is dengue. Set available_beds to 0 to demonstrate a real zero. Omitting it keeps the baseline.
- The older /weather/{district} route uses samples.json for a separate example forecast. Guntur's 10 mm sample forecast and the CSV's 52 mm historical week cover different windows. The /datasets routes read district_datasets.json.
- Next steps are to agree on reporting definitions with district staff, replace the synthetic inputs with authorized quality-checked feeds and backtest each index and capacity assumption before operational use.
