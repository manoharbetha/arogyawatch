"""One backend per process. Local demo needs no accounts or network."""
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from dotenv import dotenv_values
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout, TooManyRequests

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Settings:
    environment: str = "local"
    url: str = ""
    key: str = field(default="", repr=False)
    dsn: str = field(default="", repr=False)
    origin: str = ""
    ca: str = "system"

    @property
    def cloud(self):
        return self.environment != "local"


def parse_settings(values):
    env = values.get("AROGYA_ENV", "local")
    if env not in ("local", "staging", "production"):
        raise RuntimeError("AROGYA_ENV must be local, staging or production")
    settings = Settings(env, values.get("SUPABASE_URL", "").rstrip("/"),
                        values.get("SUPABASE_PUBLISHABLE_KEY", ""),
                        values.get("SUPABASE_DB_URL", ""),
                        values.get("AROGYA_ORIGIN", "").rstrip("/"),
                        values.get("SUPABASE_DB_CA") or "system")
    if not settings.cloud:
        if any((settings.url, settings.key, settings.dsn, settings.origin)):
            raise RuntimeError("Choose staging or production before adding Supabase settings")
        return settings
    if not (settings.url and settings.key and settings.dsn and settings.origin):
        raise RuntimeError("Missing Supabase configuration. See SUPABASE_SETUP.md")
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", settings.url):
        raise RuntimeError("Use the project's Supabase HTTPS URL")
    if not settings.key.startswith("sb_publishable_"):
        raise RuntimeError("Use a Supabase publishable key")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?", settings.origin):
        if env != "staging" or not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", settings.origin):
            raise RuntimeError("Use an HTTPS origin or staging on http://127.0.0.1:PORT")
    ref = urlsplit(settings.url).hostname.split(".")[0]
    try:
        db = urlsplit(settings.dsn)
        direct = db.hostname == f"db.{ref}.supabase.co" and db.username == "arogya_app"
        pooler = (db.hostname and db.hostname.endswith(".pooler.supabase.com")
                  and db.username == f"arogya_app.{ref}")
        valid = (db.scheme in ("postgresql", "postgres") and (direct or pooler)
                 and db.port in (None, 5432) and db.path == "/postgres"
                 and db.password and not db.query and not db.fragment)
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeError("Use the arogya_app URI for this project on port 5432 without query parameters")
    if settings.ca != "system" and not Path(settings.ca).is_file():
        raise RuntimeError("SUPABASE_DB_CA file not found")
    return settings


settings = parse_settings({**dotenv_values(ROOT / ".env", interpolate=False), **os.environ})


class Unavailable(Exception):
    """Safe to handle as HTTP 503 without returning server details."""


@lru_cache(maxsize=1)
def pool():
    # libpq verifies both the certificate chain and the database hostname.
    return ConnectionPool(settings.dsn, min_size=0, max_size=5, max_waiting=15,
                          timeout=8, open=True, check=ConnectionPool.check_connection,
                          kwargs=dict(row_factory=dict_row, connect_timeout=5,
                                      sslmode="verify-full", sslrootcert=settings.ca,
                                      prepare_threshold=None))


@asynccontextmanager
async def lifespan(app):
    if settings.cloud:
        pool()
    try:
        yield
    finally:
        if pool.cache_info().currsize:
            pool().close()
            pool.cache_clear()


@contextmanager
def postgres(snapshot=False):
    try:
        with pool().connection() as db:
            if snapshot:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            db.execute("SET LOCAL search_path TO pg_catalog, arogya")
            db.execute("SET LOCAL statement_timeout = '8s'")
            yield db
    except (psycopg.Error, PoolTimeout, TooManyRequests) as exc:
        raise Unavailable("PostgreSQL unavailable") from exc


def member(user_id):
    with postgres() as db:
        return db.execute("SELECT display_name, role FROM members WHERE user_id=%s AND active",
                          (user_id,)).fetchone()


def sample(district):
    with postgres() as db:
        row = db.execute("SELECT * FROM forecast_samples WHERE district=%s", (district,)).fetchone()
    if not row:
        raise Unavailable("Missing forecast sample")
    return row


def daily_rows(district=None):
    with postgres() as db:
        if district:
            return db.execute("SELECT * FROM weather_daily WHERE district=%s ORDER BY date",
                              (district,)).fetchall()
        return db.execute("SELECT * FROM weather_daily ORDER BY district, date").fetchall()


def district_rows(district):
    # All three reads see the same version of the data, even during a refresh.
    with postgres(snapshot=True) as db:
        daily = db.execute("SELECT * FROM weather_daily WHERE district=%s ORDER BY date", (district,)).fetchall()
        weekly = db.execute("SELECT * FROM cases_weekly WHERE district=%s ORDER BY week_end", (district,)).fetchall()
        stock = db.execute("SELECT * FROM hospital_snapshots WHERE district=%s ORDER BY as_of, facility",
                           (district,)).fetchall()
    for rows, column in [(daily, "date"), (weekly, "week_end"), (stock, "as_of")]:
        for row in rows:
            row[column] = row[column].isoformat()
    return daily, weekly, stock


def check_seed(points):
    with postgres(snapshot=True) as db:
        rows = db.execute("""
            SELECT district, latitude, longitude,
                (SELECT count(*) FROM weather_daily w WHERE w.district=d.district) AS days,
                (SELECT count(*) FROM cases_weekly c WHERE c.district=d.district) AS weeks,
                (SELECT count(*) FROM hospital_snapshots h WHERE h.district=d.district) AS facilities
            FROM districts d JOIN forecast_samples USING (district)
        """).fetchall()
        for query in ("SELECT user_id FROM members LIMIT 0", "SELECT id FROM reports LIMIT 0",
                      "SELECT reviewed_by FROM alerts LIMIT 0"):
            db.execute(query)
        return (len(rows) == len(points) and all(
            points.get(r["district"]) == (r["latitude"], r["longitude"])
            and r["days"] == 50 and r["weeks"] == 7 and r["facilities"] == 2 for r in rows))

