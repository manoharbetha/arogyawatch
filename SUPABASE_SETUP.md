# Connect ArogyaWatch to Supabase

This guide sets up one private, shared workspace with five simulated districts. It assumes a new Supabase project. The prepared files have no credentials. Running the laptop demo alone never provisions a cloud database.

## Choose where to run

| Mode | Database | Who can use it | Swagger |
| --- | --- | --- | --- |
| No .env or AROGYA_ENV=local | Local CSVs, JSON and SQLite | Anyone who can reach the server. Bind to 127.0.0.1 only | /docs |
| AROGYA_ENV=staging | Supabase PostgreSQL | Approved Supabase users | /docs |
| AROGYA_ENV=production | Supabase PostgreSQL | Approved Supabase users over HTTPS | Disabled |

Staging and production share the integration code. Use separate Supabase projects for each. Start with staging. Use simulated records only. The project has no patient record intake, external messaging or clinically validated predictions.

## 1. Install from a fresh clone

Open the folder containing weather.py in VS Code. In a PowerShell terminal, use Python 3.13 and uv.

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
.\.venv\Scripts\python.exe run_tests.py
```

Skip environment creation if you are using the configured project folder. The test runner ignores .env and Supabase environment variables.

## 2. Create the tables and load sample data

Create a separate project in the [Supabase dashboard](https://supabase.com/dashboard). Open SQL Editor as the database administrator. Open each of these files in VS Code, paste its contents into a new SQL query and run it in order.

1. [001_arogyawatch.sql](supabase/migrations/001_arogyawatch.sql) creates the private schema, a restricted login role, eight tables, constraints, indexes and access policies. Run this migration once. If a role or schema with that name already exists, inspect it before proceeding.
2. [seed.sql](supabase/seed.sql) loads 305 rows. You can rerun it. Conflicting rows are left unchanged.
3. [verify.sql](supabase/verify.sql) should return five rows. Every district should have 50 weather days, 7 case weeks, 2 facilities and 7 forecast days.

Select the **arogya** schema in the database view. Keep this schema out of exposed API schemas. FastAPI connects directly to PostgreSQL. See [Supabase database access controls](https://supabase.com/docs/guides/database/secure-data).

| Table | Seed rows | How the app uses them |
| --- | ---: | --- |
| districts | 5 | District names and representative coordinates, cross-checked against the map configuration |
| weather_daily | 250 | Daily temperature, humidity, rain, temperature flags and cutoffs |
| cases_weekly | 35 | Each week has five simulated disease counts |
| hospital_snapshots | 10 | Two fictional facilities per district with beds, staff and stock |
| forecast_samples | 5 | One current sample and seven daily rainfall amounts per district |
| members | 0 | You grant access to actual Supabase Auth user IDs |
| reports | 0 | The analysis creates a timestamped JSON report for each distinct result |
| alerts | 0 | The same transaction creates pending alerts. Reviews record the verified person and time |

The seed contains no preapproved decisions, accounts, passwords or laptop history. To recreate the SQL after intentionally changing the local samples, run `.\.venv\Scripts\python.exe build_seed.py` and review the diff. Changing existing hosted records requires a separate migration.

## 3. Set a database password for the server

The migration creates the login **arogya_app** without a password. Use an administrator connection in the PostgreSQL command-line client psql to set one privately. The web SQL editor cannot run backslash commands. Open **Connect** in Supabase for your actual database host. Download the database CA certificate from the project's SSL settings. With the PostgreSQL client installed, replace the placeholders below and run in PowerShell. The first prompt takes the project administrator password.

```powershell
psql "host=db.PROJECT_REF.supabase.co port=5432 dbname=postgres user=postgres sslmode=verify-full sslrootcert=C:/certificates/supabase-ca.crt"
```

In psql, use these commands. Enter a new, unique, strong password twice when prompted. Store it in your secret manager.

```text
\password arogya_app
\q
```

If the direct host is unreachable from your network, use the **session pooler** host from Connect, port 5432 and the administrator username `postgres.PROJECT_REF` for the password-setting step. Use the CA chain appropriate to that host. The application supports the following [Supabase connection types](https://supabase.com/docs/guides/database/connecting-to-postgres).

- Direct connection uses `postgresql://arogya_app:ENCODED_PASSWORD@db.PROJECT_REF.supabase.co:5432/postgres`.
- Session pooler uses `postgresql://arogya_app.PROJECT_REF:ENCODED_PASSWORD@POOLER_HOST:5432/postgres`. Copy the exact host ending in `.pooler.supabase.com` from Connect.

Use the new app role password in the URI, percent-encoding any special characters. Omit query parameters. The app enforces [TLS certificate and hostname checking](https://supabase.com/docs/guides/platform/ssl-enforcement). For a publicly trusted chain you can set SUPABASE_DB_CA to `system`. Keep the project administrator password and service role keys out of the app.

## 4. Add the people who can sign in

In Supabase **Authentication → Users**, create two confirmed email and password test accounts. Use unique passwords, restrict public registration and copy each user's UUID. In SQL Editor replace both placeholders and run this statement once.

```sql
insert into arogya.members (user_id, display_name, role) values
  ('ANALYST_UUID_HERE', 'Demo Analyst', 'analyst'),
  ('REVIEWER_UUID_HERE', 'Demo Reviewer', 'reviewer');
```

Both roles can see every district, run simulations and read saved reports. Only a reviewer can approve or dismiss an alert. The server checks the active membership on every protected request. To immediately block an account in ArogyaWatch while retaining its review history, set `active = false` for that UUID.

```sql
update arogya.members set active = false where user_id = 'USER_UUID_HERE';
```

## 5. Configure VS Code and start staging

Copy the template once if you have no existing configuration.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit .env locally. Set the project URL, the [publishable key](https://supabase.com/docs/guides/api/api-keys) starting with `sb_publishable_`, the restricted database URI and the CA file path. Use forward slashes in Windows paths. Leave AROGYA_ENV as staging and AROGYA_ORIGIN as `http://127.0.0.1:8073`. Never paste credentials into chat, source code, logs or browser scripts. Environment variables take priority over .env.

Stop the previous local server before using the same port. To run both together, use 8074 for staging in **both** AROGYA_ORIGIN and the server command and update the links below.

```powershell
.\.venv\Scripts\python.exe -m uvicorn weather:app --host 127.0.0.1 --port 8073
```

Restart after configuration changes. Open [readiness](http://127.0.0.1:8073/ready) first. A ready response checks the database and expected sample counts. It does not exercise real sign-in. Open the [dashboard](http://127.0.0.1:8073/demo) and sign in. The account bar should say **Supabase PostgreSQL**. If you see **local SQLite**, this process is running the laptop demo.

Optional after the seed is verified, use a second terminal to generate one baseline report per district. Repeating this command preserves earlier decisions.

```powershell
.\.venv\Scripts\python.exe create_demo_reports.py
```

## 6. Acceptance test for the judges

1. Sign in as the analyst and open **Guntur → Run analysis**. Check for 50 daily records, 104 cases in the last week, 52 mm of rain in the last seven dataset days and 31 available beds. Expand **LangGraph execution** to see twelve steps.
2. Choose **Simulate → Heavy rainfall**. The app adds 35 mm to each of seven days. The week becomes 52 + 245 = **297 mm**. Return to the baseline to see 52 mm again.
3. Open **Saved reports** and **Alert review**. An analyst can inspect the evidence. Sign out, sign in as the reviewer, choose a pending item and approve or dismiss it. Check that the reviewer name comes from the account. A final decision cannot be reversed through the app.
4. Open [Swagger](http://127.0.0.1:8073/docs) in the same browser and origin. The sign-in cookie accompanies requests automatically. Try **GET /api/v1/session**, **GET /api/v1/reports** and **GET /api/v1/alerts**. For a separate trusted API client use a current Supabase access token as a bearer token.
5. Try **GET /weather/Guntur** with mode **simulated**. The independent sample forecast totals **10 mm**. With mode **live**, inspect the source to see whether Open-Meteo answered or the sample fallback ran. Neither forecast rewrites the historical district inputs.
6. Rerun verify.sql. Reports and pending counts should reflect your actions. Restart FastAPI and reopen a saved report to prove the database retained it.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Server will not start | Check environment name, missing values, project reference, port, the role in the URI, and the CA path. Never weaken TLS validation. |
| HTTP 401 | Sign in again. The app discards refresh tokens and limits its cookie to one hour or the shorter access token lifetime. |
| HTTP 403 | Check membership, role, active flag and exact browser origin including port. Use 127.0.0.1 consistently during local staging. |
| HTTP 409 | Another reviewer already recorded a different final decision. Refresh the saved report. |
| HTTP 422 | Check the selected scenario, thresholds and required request fields. |
| HTTP 503 | Verify network, authentication service, certificate, role password, migration and seed. No writes switch to SQLite on failure. |
| Swagger returns 404 | Production disables the schema and documentation endpoints. Use staging for evaluation. |

## Before a public launch

- Keep production secrets in the hosting platform. Use a separate project, an HTTPS origin, a trusted reverse proxy, rate limits on login and analysis, request size limits, monitoring, access reviews and tested backups. Do not log passwords, tokens, connection strings, review notes or full report bodies.
- The [Dockerfile](Dockerfile) defaults to production. Build with `docker build -t arogyawatch .`. Supply the five environment values plus the CA setting at runtime, mount the CA certificate read-only, preserve the public Host header and send traffic to port 8073 through the proxy. The health probe calls /ready. Each worker uses up to five PostgreSQL connections.
- Verify logins, reviewer restrictions, session expiry, network failures, restore procedures and realistic concurrent load on your own staging deployment. Sign-out clears the browser cookie and requests Supabase sign-out. [Existing access tokens can remain valid until expiry](https://supabase.com/docs/reference/javascript/auth-signout).
- This version is for synthetic evaluation. Before use with real health data, redesign the data intake and access model for the intended organization, validate the scoring and demand rules with qualified reviewers and complete privacy, clinical safety and security reviews. No external alert delivery is enabled.
