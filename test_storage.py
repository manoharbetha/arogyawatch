"""Local unit tests. No cloud account is contacted."""
import unittest
import database

if database.settings.cloud:
    raise unittest.SkipTest("Run run_tests.py to isolate tests from your Supabase settings")
from unittest.mock import patch
from uuid import UUID

import httpx
from fastapi.testclient import TestClient

import auth
from build_seed import build
import database
from weather import app

STAGING = dict(AROGYA_ENV="staging", AROGYA_ORIGIN="http://127.0.0.1:8073",
               SUPABASE_URL="https://example.supabase.co",
               SUPABASE_DB_URL="postgresql://arogya_app:example@db.example.supabase.co:5432/postgres",
               SUPABASE_PUBLISHABLE_KEY="sb_publishable_example")
USER = "00000000-0000-4000-8000-000000000001"


class ConfigTests(unittest.TestCase):
    def test_seed_up_to_date(self):
        self.assertEqual(build(), (database.ROOT / "supabase/seed.sql").read_text(encoding="utf-8"))

    def test_fail_closed(self):
        self.assertFalse(database.parse_settings({}).cloud)
        for settings in [{"SUPABASE_DB_URL": "incomplete"}, {"AROGYA_ENV": "production"},
                         dict(STAGING, AROGYA_ENV="production"),
                         dict(STAGING, SUPABASE_URL="http://example.supabase.co"),
                         dict(STAGING, SUPABASE_DB_URL=STAGING["SUPABASE_DB_URL"] + "?sslmode=disable"),
                         dict(STAGING, SUPABASE_DB_URL=STAGING["SUPABASE_DB_URL"].replace("arogya_app", "postgres")),
                         dict(STAGING, SUPABASE_PUBLISHABLE_KEY="sb_secret_invalid")]:
            with self.assertRaises(RuntimeError):
                database.parse_settings(settings)

    def test_secure_config(self):
        config = database.parse_settings(dict(STAGING, AROGYA_ENV="production",
            AROGYA_ORIGIN="https://app.example.org",
            SUPABASE_DB_URL="postgresql://arogya_app.example:example@aws-0-x.pooler.supabase.com:5432/postgres"))
        self.assertTrue(config.cloud)
        self.assertNotIn(config.dsn, repr(config))
        self.assertNotIn(config.key, repr(config))


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(database, "settings", database.parse_settings(STAGING)))
        self.client = TestClient(app, base_url=STAGING["AROGYA_ORIGIN"])
        self.headers = {"Authorization": "Bearer example-token"}
        self.origin = {"Origin": STAGING["AROGYA_ORIGIN"]}
        # Always prevent these tests from making external calls.
        self.auth = self.enterContext(patch.object(auth.httpx, "request"))
        self.member = self.enterContext(patch.object(database, "member", return_value=None))
        self.auth.return_value = httpx.Response(200, json={"id": USER}, request=httpx.Request("GET", "https://example.org"))

    def test_auth_required_and_membership_checked(self):
        for route in ["/datasets", "/weather/Guntur", "/api/v1/alerts", "/api/v1/reports",
                      "/api/v1/overview", "/api/v1/session", "/api/v1/report/Guntur"]:
            self.assertEqual(self.client.get(route).status_code, 401)
        self.auth.assert_not_called()
        self.assertEqual(self.client.get("/api/v1/session", headers=self.headers).status_code, 403)
        self.member.assert_called_once_with(UUID(USER))

    def test_failed_auth_and_database_are_sanitized(self):
        self.auth.side_effect = httpx.TimeoutException("private token")
        response = self.client.get("/api/v1/session", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)
        with patch.object(database, "check_seed", side_effect=database.Unavailable("private info")):
            response = self.client.get("/ready")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("private", response.text)

    def test_login_and_cookie_guard(self):
        self.member.return_value = {"role": "analyst", "display_name": "A"}
        login = dict(email="a@example.org", password="temporary")
        self.assertEqual(self.client.post("/api/v1/session", json=login).status_code, 403)
        self.auth.side_effect = [httpx.Response(200, request=httpx.Request("POST", "https://example.org"),
                                                json={"access_token": "example-token", "expires_in": 3600}),
                                 self.auth.return_value]
        result = self.client.post("/api/v1/session", headers=self.origin, json=login)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("example-token", result.text)
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertIn("SameSite=strict", result.headers["set-cookie"])
        self.assertEqual(self.client.post("/api/v1/analyze/Guntur", json={}).status_code, 403)
        self.auth.side_effect = None
        self.assertEqual(self.client.get("/api/v1/session").json()["role"], "analyst")
        self.assertEqual(self.client.delete("/api/v1/session", headers=self.origin).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/session").status_code, 401)

    def test_analyst_cannot_approve(self):
        self.member.return_value = {"role": "analyst", "display_name": "A"}
        response = self.client.post("/api/v1/reports/id/alerts/id/review", headers=self.headers,
                                    json={"status": "approved", "reviewer": "Reviewer"})
        self.assertEqual(response.status_code, 403)
