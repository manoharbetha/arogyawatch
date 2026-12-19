"""PostgreSQL acceptance test. Only the isolated runner supplies the temporary database."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from unittest.mock import patch
from uuid import uuid4


def launch():
    # pgserver is an optional test tool for Python 3.12, outside the app's environment.
    import pgserver
    server = pgserver.get_server(Path(mkdtemp()), cleanup_mode="delete")
    python = Path(".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    subprocess.run([str(python.resolve()), "-B", __file__, "--child"],
                   input=server.get_uri(), text=True, check=True)


def exercise():
    from fastapi.testclient import TestClient
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    uri = sys.stdin.read().strip()
    target = conninfo_to_dict(uri)
    if target.get("host") not in ("localhost", "127.0.0.1", "::1") and not target.get("host", "").startswith("/"):
        raise RuntimeError("Requires an isolated loopback PostgreSQL server")
    analyst, reviewer = uuid4(), uuid4()
    with psycopg.connect(uri, autocommit=True) as admin:
        if admin.execute("SELECT to_regnamespace('arogya')").fetchone()[0] is not None:
            raise RuntimeError("This test needs a new, empty instance")
        for path in ["supabase/migrations/001_arogyawatch.sql", "supabase/seed.sql", "supabase/seed.sql"]:
            admin.execute(Path(path).read_text(encoding="utf-8"))
        admin.execute("""INSERT INTO arogya.members(user_id,display_name,role)
                         VALUES (%s,'Test Analyst','analyst'),(%s,'Test Reviewer','reviewer')""",
                      (analyst, reviewer))
        for table, count in (("districts",5), ("weather_daily",250), ("cases_weekly",35),
                             ("hospital_snapshots",10), ("forecast_samples",5)):
            assert admin.execute(f"SELECT count(*) FROM arogya.{table}").fetchone()[0] == count
        print("PASS  Migration, repeatable seed and exact row counts")

    # Run the real application queries with the privileges granted to arogya_app.
    def restrict(connection):
        connection.execute("SET ROLE arogya_app")
        connection.commit()

    def fake_auth(method, path, token=None, **kwargs):
        assert (method, path) == ("GET", "user")
        return {"id": str({"analyst": analyst, "reviewer": reviewer}[token])}

    with patch.dict(os.environ, {}, clear=False), patch("dotenv.dotenv_values", return_value={}):
        for key in list(os.environ):
            if key.startswith(("AROGYA_", "SUPABASE_")):
                del os.environ[key]
        import database
        from guntur_data import POINTS, load_inputs
        local = {district: load_inputs(district) for district in POINTS}
        database.settings = database.Settings("production", origin="https://app.example.org")
        from weather import app
        import auth
        import create_demo_reports

    with ConnectionPool(uri, min_size=1, max_size=3, configure=restrict,
                        kwargs={"row_factory": dict_row}) as pool, \
            patch.object(database, "pool", return_value=pool), \
            patch.object(auth, "auth_call", side_effect=fake_auth):
        with pool.connection() as db:
            assert db.execute("SELECT current_user AS role").fetchone()["role"] == "arogya_app"
        for sql in ("UPDATE arogya.weather_daily SET rain_mm=0",
                    "DELETE FROM arogya.reports", "UPDATE arogya.members SET active=false"):
            try:
                with pool.connection() as db:
                    db.execute(sql)
            except psycopg.errors.InsufficientPrivilege:
                continue
            raise AssertionError("Excessive database permissions")
        print("PASS  Restricted database role cannot edit inputs or users or delete reports")
        for district in POINTS:
            stored = load_inputs(district)
            for key in ("cleaned_data", "cases", "inventory"):
                assert stored[key] == local[district][key], (district, key)
        create_demo_reports.main()
        with psycopg.connect(uri, autocommit=True) as admin:
            summary = admin.execute(Path("supabase/verify.sql").read_text(encoding="utf-8")).fetchall()
            assert len(summary) == 5
            assert all(row[1:6] == (50, 7, 2, 7, 1) and row[6] > 0 for row in summary)
        print("PASS  Operator command creates five baseline reports with pending alerts")
        c = TestClient(app, base_url="https://app.example.org")
        assert c.get("/ready", headers={"Host":"wrong.example.org"}).status_code == 400
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404
        assert c.get("/ready").status_code == 200
        assert c.get("/api/v1/overview").status_code == 401
        c.headers.update({"Authorization": "Bearer analyst"})
        assert len(c.get("/api/v1/overview").json()["districts"]) == 5
        assert c.get("/datasets").json()["total_rows"] == 250
        for district in POINTS:
            assert c.get("/datasets/"+district).json()["total_rows"] == 50
            sample = c.get("/weather/"+district+"?mode=simulated").json()
            assert len(sample["forecast"]["days"]) == 7
            result = c.post("/api/v1/analyze/"+district, json={})
            assert result.status_code == 200, result.text[:500]
            report = result.json()
            assert len(report["execution"]) == 12 and report["alerts"]
            assert report["data_sources"]["storage"] == "Supabase PostgreSQL"
            assert c.get("/api/v1/report/"+district).json()["report_id"] == report["report_id"]
        print("PASS  All five districts match local inputs and complete all 12 nodes")
        scenario = c.post("/api/v1/simulate/Guntur", json={"mode":"heavy_rainfall"}).json()
        assert scenario["latest_week"]["rain_mm"] == 297
        assert c.get("/api/v1/report/Guntur").json()["latest_week"]["rain_mm"] == 52
        assert len(c.get("/api/v1/reports").json()) == 6
        assert len(c.get("/api/v1/reports?district=Guntur").json()) == 2
        path = "/api/v1/reports/" + scenario["report_id"] + "/alerts/" + scenario["alerts"][0]["id"] + "/review"
        decision = {"reviewer":"Forged Name","note":"Checked","status":"approved"}
        assert c.post(path, json=decision).status_code == 403
        c.headers.update({"Authorization": "Bearer reviewer"})
        response = c.post(path, json=decision)
        assert response.status_code == 200, response.text[:500]
        assert response.json()["reviewer"] == "Test Reviewer"
        assert c.post(path, json=decision).json() == response.json()
        assert c.post(path, json=dict(decision, status="dismissed")).status_code == 409
        repeat = c.post("/api/v1/simulate/Guntur", json={"mode":"heavy_rainfall"}).json()
        assert scenario["report_id"] == repeat["report_id"]
        assert repeat["pending_reviews"] == scenario["pending_reviews"] - 1
        assert len(c.get("/api/v1/alerts?status=approved").json()) == 1
        with pool.connection() as db:
            assert db.execute("UPDATE arogya.alerts SET note='overwrite' WHERE status='approved'").rowcount == 0
            row = db.execute("SELECT reviewed_by FROM arogya.alerts WHERE status='approved'").fetchone()
            assert row["reviewed_by"] == reviewer
        with psycopg.connect(uri, autocommit=True) as admin:
            admin.execute("UPDATE arogya.members SET active=false WHERE user_id=%s", (reviewer,))
        assert c.get("/api/v1/reports").status_code == 403
        print("PASS  Guntur simulation, report history, verified reviews, conflict handling and revocation")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run tests without Python optimization")
    exercise() if sys.argv[1:] == ["--child"] else launch()
