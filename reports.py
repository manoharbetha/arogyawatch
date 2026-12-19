"""Durable report snapshots and internal review decisions for SQLite and PostgreSQL."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256

import database
from psycopg.types.json import Jsonb
from guntur_data import ROOT

DATABASE = ROOT / "data" / "arogyawatch.sqlite3"


class PostgresReports:
    """Translate only fixed SQL placeholders. Parameter values always go through the driver."""

    def __init__(self, db):
        self.db = db

    def execute(self, statement, values=()):
        return self.db.execute(statement.replace("?", "%s"), values)

    def executemany(self, statement, rows):
        with self.db.cursor() as cursor:
            cursor.executemany(statement.replace("?", "%s"), rows)


def encode(value):
    return Jsonb(value) if database.settings.cloud else json.dumps(value, allow_nan=False)


def decode(value):
    return value if isinstance(value, dict) else json.loads(value)


@contextmanager
def connection():
    if database.settings.cloud:
        with database.postgres() as db:
            yield PostgresReports(db)
        return
    db = sqlite3.connect(DATABASE, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                district TEXT NOT NULL,
                mode TEXT NOT NULL,
                saved_at TEXT NOT NULL,
                last_run TEXT NOT NULL,
                summary TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_district ON reports(district, mode, last_run);
            CREATE TABLE IF NOT EXISTS alerts (
                report_id TEXT NOT NULL REFERENCES reports(id),
                alert_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(status IN ('pending', 'approved', 'dismissed')),
                reviewer TEXT,
                note TEXT,
                reviewed_at TEXT,
                PRIMARY KEY(report_id, alert_id)
            );
        """)
        with db:
            yield db
    finally:
        db.close()


def alert_from_row(row):
    alert = decode(row["payload"])
    alert.update(status=row["status"], reviewer=row["reviewer"],
                 note=row["note"], reviewed_at=row["reviewed_at"])
    return alert


def attach_reviews(db, report, report_id, saved_at):
    rows = db.execute("SELECT * FROM alerts WHERE report_id=? ORDER BY alert_id", (report_id,))
    alerts = [alert_from_row(row) for row in rows]
    return {**report, "report_id": report_id, "saved_at": saved_at, "alerts": alerts,
            "pending_reviews": sum(alert["status"] == "pending" for alert in alerts)}


def save(report):
    # Reruns with the same inputs and results keep their prior review decisions.
    stable = {k: v for k, v in report.items() if k not in ("completed_at", "execution")}
    serialized = json.dumps(stable, sort_keys=True, allow_nan=False)
    report_id = sha256(serialized.encode()).hexdigest()[:24]
    timestamp = report["completed_at"]
    payload = encode(report)
    with connection() as db:
        db.execute("""
            INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET last_run = 
                CASE WHEN reports.last_run < excluded.last_run THEN excluded.last_run ELSE reports.last_run END
        """, (report_id, report["district"], report["mode"], timestamp, timestamp,
              report["executive_summary"], payload))
        db.executemany("""
            INSERT INTO alerts(report_id, alert_id, payload) VALUES (?, ?, ?)
            ON CONFLICT(report_id, alert_id) DO NOTHING
        """, [(report_id, item["id"], encode(item)) for item in report["alerts"]])
        saved_at = db.execute("SELECT saved_at FROM reports WHERE id=?", (report_id,)).fetchone()["saved_at"]
        return attach_reviews(db, report, report_id, saved_at)


def load(report_id=None, district=None):
    with connection() as db:
        if report_id:
            row = db.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        else:
            row = db.execute("""
                SELECT * FROM reports WHERE district=? AND mode='dataset'
                ORDER BY last_run DESC LIMIT 1
            """, (district,)).fetchone()
        if row:
            return attach_reviews(db, decode(row["payload"]), row["id"], row["saved_at"])


def history(district=None):
    with connection() as db:
        rows = db.execute("""
            SELECT r.id AS report_id, r.district, r.mode, r.saved_at, r.last_run, r.summary,
                   count(a.alert_id) AS alert_count,
                   count(CASE WHEN a.status='pending' THEN 1 END) AS pending_reviews
            FROM reports r LEFT JOIN alerts a ON r.id=a.report_id
            WHERE (CAST(? AS TEXT) IS NULL OR r.district=?)
            GROUP BY r.id ORDER BY r.last_run DESC
        """, (district, district))
        return [dict(row) for row in rows]


def queue(district=None, status=None):
    with connection() as db:
        rows = db.execute("""
            SELECT a.*, r.district, r.mode, r.saved_at FROM alerts a
            JOIN reports r ON r.id=a.report_id
            WHERE (CAST(? AS TEXT) IS NULL OR r.district=?) AND (CAST(? AS TEXT) IS NULL OR a.status=?)
            ORDER BY r.last_run DESC, a.alert_id
        """, (district, district, status, status))
        return [dict(alert_from_row(row), report_id=row["report_id"], district=row["district"],
                     mode=row["mode"], saved_at=row["saved_at"]) for row in rows]


class ReviewConflict(Exception):
    pass


def decide(report_id, alert_id, decision, user_id=None):
    with connection() as db:
        # The first final decision wins, even when two tabs submit together.
        values = (decision.status, decision.reviewer, decision.note, datetime.now(timezone.utc).isoformat())
        if database.settings.cloud:
            db.execute("""
                UPDATE alerts SET status=?, reviewer=?, note=?, reviewed_at=?, reviewed_by=?
                WHERE report_id=? AND alert_id=? AND status='pending'
            """, (*values, user_id, report_id, alert_id))
        else:
            db.execute("""
                UPDATE alerts SET status=?, reviewer=?, note=?, reviewed_at=?
                WHERE report_id=? AND alert_id=? AND status='pending'
            """, (*values, report_id, alert_id))
        row = db.execute("SELECT * FROM alerts WHERE report_id=? AND alert_id=?",
                         (report_id, alert_id)).fetchone()
        if row is None:
            return None
        if database.settings.cloud and row["reviewed_by"] != user_id:
            raise ReviewConflict
        if (row["status"], row["reviewer"], row["note"]) != (decision.status, decision.reviewer, decision.note):
            raise ReviewConflict
        return alert_from_row(row)
