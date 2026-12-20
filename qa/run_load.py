"""Run bounded Locust profiles against a disposable loopback instance.

This process uses the application's Python. Locust runs in a separate environment.
The optional PostgreSQL runner creates its own database and passes its URI on stdin.
"""
import argparse
import csv
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
for name in list(os.environ):
    if name.startswith(("AROGYA_", "SUPABASE_", "LANGCHAIN_", "LANGSMITH_", "LOCUST_", "PG")):
        del os.environ[name]

import uvicorn

with patch("dotenv.dotenv_values", return_value={}):
    import database

if database.settings.cloud:
    raise SystemExit("Load tests require isolated settings")


def use_postgres(uri, origin, token):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
    from functools import lru_cache
    import auth

    settings = conninfo_to_dict(uri)
    if settings.get("host") not in ("127.0.0.1", "localhost", "::1") and not settings.get("host", "").startswith("/"):
        raise RuntimeError("Only the temporary server created by qa/pg_load.py is supported")
    actor = uuid4()
    with psycopg.connect(uri, autocommit=True) as admin:
        if admin.execute("select to_regnamespace('arogya')").fetchone()[0] is not None:
            raise RuntimeError("Database must be empty")
        for path in ("supabase/migrations/001_arogyawatch.sql", "supabase/seed.sql"):
            admin.execute(Path(path).read_text(encoding="utf-8"))
        admin.execute("INSERT INTO arogya.members(user_id,display_name,role) VALUES (%s,'Load Tester','analyst')", (actor,))
        print("PostgreSQL", admin.info.server_version, flush=True)

    def restrict(conn):
        conn.execute("SET ROLE arogya_app")
        conn.commit()

    @lru_cache(maxsize=1)
    def local_pool():
        return ConnectionPool(uri, min_size=0, max_size=5, max_waiting=15, timeout=8,
                              configure=restrict, check=ConnectionPool.check_connection,
                              kwargs={"row_factory": dict_row, "prepare_threshold": None})

    def local_auth(method, path, **options):
        if (method, path, options.get("token")) != ("GET", "user", token):
            raise RuntimeError("Unexpected auth request")
        return {"id": str(actor)}

    database.settings = database.Settings("staging", origin=origin)
    database.pool = local_pool
    auth.auth_call = local_auth


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--locust-python", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--profiles", default="1x30,5x45,15x60",
                        help="Comma-separated users x seconds, e.g. 5x45")
    parser.add_argument("--pg-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    profiles = [tuple(map(int, p.split("x"))) for p in args.profiles.split(",")]
    if any(not (1 <= n <= 50 and 5 <= t <= 600) for n, t in profiles):
        raise SystemExit("Choose 1-50 users and 5-600 seconds per run")
    runner = args.locust_python.resolve(strict=True)
    results = args.results.resolve()
    results.mkdir(parents=True, exist_ok=True)
    backend = "postgres" if args.pg_child else "sqlite"
    with TemporaryDirectory() as directory, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        target = "http://127.0.0.1:" + str(sock.getsockname()[1])
        token = secrets.token_urlsafe(32)
        if args.pg_child:
            use_postgres(sys.stdin.read().strip(), target, token)
        from weather import app
        import reports
        from health_api import run_analysis
        from guntur_data import POINTS, Scenario
        reports.DATABASE = Path(directory) / "load.sqlite3"
        for district in POINTS:
            run_analysis(district, Scenario())
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, workers=1))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = monotonic() + 25
        while not server.started:
            if monotonic() > deadline or not thread.is_alive():
                raise RuntimeError("Local server startup failed")
            sleep(0.1)
        failed = False
        try:
            env = dict(os.environ, AROGYA_TEST_TOKEN=token, AROGYA_TEST_TARGET=target,
                       NO_PROXY="127.0.0.1,localhost", PYTHONDONTWRITEBYTECODE="1",
                       LOCUST_SKIP_VERSION_CHECK="1", PYTHONUTF8="1")
            for n, t in profiles:
                name = f"{backend}_{n}u_{t}s"
                print("Starting", name, flush=True)
                command = [str(runner), "-m", "locust", "-f", str(ROOT / "qa/locustfile.py"),
                           "--headless", "--only-summary", "--stop-timeout", "35",
                           "--host", target, "-u", str(n), "-r", str(min(n, 3)), "-t", f"{t}s",
                           "--csv", name, "--html", name + ".html"]
                with (results / (name + ".log")).open("w", encoding="utf-8") as log:
                    proc = subprocess.run(command, cwd=results, env=env, stdout=log,
                                          stderr=subprocess.STDOUT, timeout=t + 100)
                stats = results / (name + "_stats.csv")
                if not stats.exists():
                    raise RuntimeError("No statistics produced. See " + name + ".log")
                with stats.open(encoding="utf-8-sig", newline="") as stream:
                    data = list(csv.DictReader(stream))
                total = next(row for row in data if row["Name"] == "Aggregated")
                bad = proc.returncode != 0 or int(total["Failure Count"]) or not int(total["Request Count"])
                failed = failed or bool(bad)
                print(name, {k: total[k] for k in ("Request Count", "Failure Count", "50%", "95%", "99%",
                                                  "Requests/s")}, flush=True)
            # The warm-up and the simulated writes must leave the five baselines intact.
            history = reports.history()
            assert sum(item["mode"] == "dataset" for item in history) == 5
            assert len(history) == len({(item["district"], item["mode"]) for item in history})
            assert reports.load(district="Guntur")["latest_week"]["rain_mm"] == 52
            print("Baseline and duplicate checks passed for", backend, flush=True)
        finally:
            server.should_exit = True
            thread.join(timeout=30)
        if failed:
            raise SystemExit("At least one load test reported a failure")


if __name__ == "__main__":
    run()
