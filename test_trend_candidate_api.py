"""Flask contract tests for authenticated trend ingestion and editorial review."""

import base64
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import database
from flask import Flask
from dashboard_auth import install_dashboard_auth, save_dashboard_credentials
from trend_candidate_routes import trend_candidates_bp
from trend_candidate_store import EXPECTED_FEED_URL, ensure_trend_candidate_table


class TrendCandidateRouteTests(unittest.TestCase):
    """Exercise endpoint auth, validation, durable read-back, and read-only access."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.original_db_path = database.DB_PATH
        database.DB_PATH = str(Path(self.temp_dir.name) / "route-test.sqlite")
        self.key_path = Path(self.temp_dir.name) / "ingest.key"
        self.key_path.write_text("test-only-trend-ingest-key-1234567890", encoding="utf-8")
        self.key_path.chmod(0o600)
        self.auth_path = Path(self.temp_dir.name) / "dashboard-auth.json"
        save_dashboard_credentials("test-admin", "synthetic-review-password-123", self.auth_path)

        self.app = Flask(__name__)
        self.app.config["TESTING"] = True
        self.app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
        self.app.config["TREND_INGEST_KEY_FILE"] = str(self.key_path)
        self.app.config["MACHINE_API_KEY_FILE"] = str(self.key_path)
        self.app.config["DASHBOARD_AUTH_FILE"] = str(self.auth_path)
        self.app.register_blueprint(trend_candidates_bp)
        install_dashboard_auth(self.app)
        ensure_trend_candidate_table()
        self.client = self.app.test_client()
        self.headers = {"X-Trend-Ingest-Key": "test-only-trend-ingest-key-1234567890"}
        basic = base64.b64encode(b"test-admin:synthetic-review-password-123").decode()
        self.browser_headers = {"Authorization": f"Basic {basic}"}
        self.csrf_headers = {
            **self.browser_headers,
            "Origin": "http://localhost",
            "X-Requested-With": "XMLHttpRequest",
        }

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    @staticmethod
    def make_digest():
        """Build the minimal review-only shape emitted by the n8n classifier."""
        item = {
            "topic": "website security for small business",
            "status": "potential_fit_needs_review",
            "matched_terms": ["website", "small business"],
            "approximate_search_interest": "2,000+",
            "trend_published_at": "Wed, 18 Nov 2026 05:10:00 -0800",
            "news_context": [
                {"title": "Example report", "source": "Example News", "url": "https://example.com/story"}
            ],
            "source": "Google Trends Trending Now RSS (United Kingdom)",
            "source_feed_url": EXPECTED_FEED_URL,
            "source_page_url": "https://trends.google.com/trending?geo=GB",
            "editorial_note": "Human review required.",
        }
        return {
            "report_type": "review_only_trend_digest",
            "client_id": 1,
            "client": "PDH Web Development",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "source_feed_url": EXPECTED_FEED_URL,
            "publishing_enabled": False,
            "potential_fits": [item],
            "unmatched_trends": [],
        }

    def test_ingestion_fails_closed_without_key_or_with_wrong_key(self):
        digest = self.make_digest()
        self.assertEqual(self.client.post("/api/trend-candidates/ingest", json=digest).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/trend-candidates/ingest",
                json=digest,
                headers={"X-Trend-Ingest-Key": "wrong-key"},
            ).status_code,
            401,
        )

    def test_ingestion_requires_private_key_file_and_json(self):
        self.key_path.chmod(0o644)
        response = self.client.post(
            "/api/trend-candidates/ingest",
            json=self.make_digest(),
            headers={**self.csrf_headers, **self.headers},
        )
        self.assertEqual(response.status_code, 503)
        self.key_path.chmod(0o600)
        response = self.client.post(
            "/api/trend-candidates/ingest",
            data="{}",
            headers={**self.headers, "Content-Type": "text/plain"},
        )
        self.assertEqual(response.status_code, 415)

    def test_ingestion_key_rejects_symlinked_files(self):
        target = Path(self.temp_dir.name) / "real-ingest.key"
        target.write_text("test-only-trend-ingest-key-1234567890", encoding="utf-8")
        target.chmod(0o600)
        self.key_path.unlink()
        self.key_path.symlink_to(target)

        response = self.client.post(
            "/api/trend-candidates/ingest",
            json=self.make_digest(),
            headers={**self.csrf_headers, **self.headers},
        )
        self.assertEqual(response.status_code, 503)

    def test_ingestion_persists_and_read_endpoint_returns_review_only_record(self):
        response = self.client.post(
            "/api/trend-candidates/ingest", json=self.make_digest(), headers=self.headers
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["inserted"], 1)
        self.assertEqual(response.json["updated"], 0)

        readback = self.client.get("/api/clients/1/trend-candidates?limit=10", headers=self.browser_headers)
        self.assertEqual(readback.status_code, 200)
        self.assertEqual(readback.json["count"], 1)
        record = readback.json["items"][0]
        self.assertEqual(record["review_state"], "pending_review")
        self.assertEqual(record["topic"], "website security for small business")
        self.assertEqual(record["news_context"][0]["url"], "https://example.com/story")

    def test_read_endpoint_does_not_expose_other_client_records(self):
        response = self.client.get("/api/clients/3/trend-candidates", headers=self.browser_headers)
        self.assertEqual(response.status_code, 404)

    def test_invalid_publishable_digest_is_rejected_without_writing(self):
        digest = self.make_digest()
        digest["publishing_enabled"] = True
        response = self.client.post(
            "/api/trend-candidates/ingest", json=digest, headers=self.headers
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/clients/1/trend-candidates", headers=self.browser_headers).json["count"], 0)

    def test_review_requires_browser_auth_and_csrf_then_reads_back_exact_state(self):
        ingested = self.client.post(
            "/api/trend-candidates/ingest", json=self.make_digest(), headers=self.headers
        )
        self.assertEqual(ingested.status_code, 201)
        candidate_id = self.client.get(
            "/api/clients/1/trend-candidates", headers=self.browser_headers
        ).json["items"][0]["id"]
        route = f"/api/clients/1/trend-candidates/{candidate_id}/review"

        self.assertEqual(self.client.post(route, json={"decision": "approve"}).status_code, 401)
        self.assertEqual(
            self.client.post(route, json={"decision": "approve"}, headers=self.headers).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(route, json={"decision": "approve"}, headers=self.browser_headers).status_code,
            403,
        )
        wrong_origin = {**self.csrf_headers, "Origin": "https://attacker.example"}
        self.assertEqual(
            self.client.post(route, json={"decision": "approve"}, headers=wrong_origin).status_code,
            403,
        )

        response = self.client.post(
            route, json={"decision": "approve"}, headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "updated")
        self.assertEqual(response.json["item"]["review_state"], "selected_for_drafting")
        self.assertEqual(response.json["item"]["reviewed_by"], "test-admin")
        self.assertTrue(response.json["item"]["reviewed_at"])
        readback = self.client.get(
            "/api/clients/1/trend-candidates", headers=self.browser_headers
        ).json["items"][0]
        self.assertEqual(readback["review_state"], "selected_for_drafting")
        self.assertEqual(readback["reviewed_by"], "test-admin")

    def test_review_reject_and_reopen_are_readback_safe(self):
        self.client.post("/api/trend-candidates/ingest", json=self.make_digest(), headers=self.headers)
        candidate_id = self.client.get(
            "/api/clients/1/trend-candidates", headers=self.browser_headers
        ).json["items"][0]["id"]
        route = f"/api/clients/1/trend-candidates/{candidate_id}/review"
        for decision, expected_state in (("reject", "dismissed"), ("reopen", "pending_review")):
            response = self.client.post(route, json={"decision": decision}, headers=self.csrf_headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["item"]["review_state"], expected_state)

    def test_context_only_and_invalid_review_requests_fail_without_state_change(self):
        digest = self.make_digest()
        item = digest["potential_fits"].pop()
        item["status"] = "unmatched_context_only"
        item["matched_terms"] = []
        digest["unmatched_trends"] = [item]
        self.client.post("/api/trend-candidates/ingest", json=digest, headers=self.headers)
        candidate = self.client.get(
            "/api/clients/1/trend-candidates", headers=self.browser_headers
        ).json["items"][0]
        route = f"/api/clients/1/trend-candidates/{candidate['id']}/review"
        for decision in ("approve", "reject"):
            response = self.client.post(route, json={"decision": decision}, headers=self.csrf_headers)
            self.assertEqual(response.status_code, 409)
        invalid = self.client.post(route, json={"decision": "publish"}, headers=self.csrf_headers)
        self.assertEqual(invalid.status_code, 400)
        missing = self.client.post(
            "/api/clients/1/trend-candidates/999/review",
            json={"decision": "approve"},
            headers=self.csrf_headers,
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.get(
            "/api/clients/1/trend-candidates", headers=self.browser_headers
        ).json["items"][0]["review_state"], "context_only")


if __name__ == "__main__":
    unittest.main()
