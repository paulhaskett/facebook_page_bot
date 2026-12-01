"""Tests for Basic Auth, CSRF and the allowlisted n8n machine API surface.

The test Flask app uses only harmless mock routes. No real Facebook or n8n
publishing action is called, and credentials are synthetic temporary fixtures.
"""

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

from flask import Flask, jsonify

from dashboard_auth import (
    install_dashboard_auth, machine_client_is_publishable,
    project_machine_clients, save_dashboard_credentials,
)


class DashboardAuthTests(unittest.TestCase):
    """Verify browser, machine and health requests fail closed by default."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        root = Path(self.temp_dir.name)
        self.password_path = root / "dashboard-auth.json"
        self.machine_key_path = root / "machine.key"
        self.machine_key_path.write_text("synthetic-machine-key-for-tests-0123456789", encoding="utf-8")
        self.machine_key_path.chmod(0o600)
        save_dashboard_credentials(
            "test-admin", "synthetic-local-password-long-enough", self.password_path
        )

        self.app = Flask(__name__)
        self.app.config.update(
            TESTING=True,
            DASHBOARD_AUTH_FILE=str(self.password_path),
            MACHINE_API_KEY_FILE=str(self.machine_key_path),
            DASHBOARD_TRUSTED_PROXY_IPS={"192.168.0.9"},
            DASHBOARD_ALLOWED_HOSTS={"fb-page-bot.haskhomelab.duckdns.org"},
        )
        install_dashboard_auth(self.app)
        self.app.add_url_rule("/health", endpoint="health", view_func=lambda: jsonify({"status": "ok"}), methods=["GET"])
        self.app.add_url_rule("/", endpoint="index", view_func=lambda: "dashboard", methods=["GET"])
        self.app.add_url_rule("/api/clients", endpoint="clients", view_func=lambda: jsonify([{"id": 1}]), methods=["GET"])
        self.app.add_url_rule(
            "/api/clients/1/post", endpoint="post", view_func=lambda: jsonify({"status": "mock-post-route"}), methods=["POST"]
        )
        self.app.add_url_rule(
            "/api/clients/1/generate-video", endpoint="video", view_func=lambda: jsonify({"status": "mock-video-route"}), methods=["POST"]
        )
        self.app.add_url_rule(
            "/api/trend-candidates/ingest", endpoint="ingest", view_func=lambda: jsonify({"status": "mock-ingest-route"}), methods=["POST"]
        )
        self.app.add_url_rule(
            "/api/clients/1/pause", endpoint="pause", view_func=lambda: jsonify({"status": "should-not-be-machine-allowed"}), methods=["POST"]
        )
        self.client = self.app.test_client()
        token = base64.b64encode(b"test-admin:synthetic-local-password-long-enough").decode()
        self.browser_headers = {"Authorization": f"Basic {token}"}
        self.machine_headers = {"X-Trend-Ingest-Key": "synthetic-machine-key-for-tests-0123456789"}

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_health_is_public_but_dashboard_and_sensitive_reads_require_basic_auth(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("WWW-Authenticate", response.headers)
        self.assertEqual(self.client.get("/", headers=self.browser_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/clients").status_code, 401)
        self.assertEqual(self.client.get("/api/clients", headers=self.browser_headers).status_code, 200)

    def test_basic_auth_is_restricted_to_loopback_and_mutations_require_origin_and_header(self):
        remote_env = {"REMOTE_ADDR": "192.168.0.129"}
        blocked = self.client.get("/", headers=self.browser_headers, environ_overrides=remote_env)
        self.assertEqual(blocked.status_code, 403)

        bad_password = base64.b64encode(b"test-admin:wrong-password-at-all").decode()
        self.assertEqual(self.client.get("/", headers={"Authorization": f"Basic {bad_password}"}).status_code, 401)
        self.assertEqual(self.client.post("/api/clients/1/pause", headers=self.browser_headers).status_code, 403)

        csrf_headers = {**self.browser_headers, "X-Requested-With": "XMLHttpRequest"}
        wrong_origin = self.client.post(
            "/api/clients/1/pause",
            headers={**csrf_headers, "Origin": "https://attacker.example"},
        )
        self.assertEqual(wrong_origin.status_code, 403)
        allowed = self.client.post(
            "/api/clients/1/pause",
            headers={**csrf_headers, "Origin": "http://localhost"},
        )
        self.assertEqual(allowed.status_code, 200)

    def test_trusted_https_proxy_is_limited_to_pinned_peer_scheme_and_host(self):
        proxy_env = {"REMOTE_ADDR": "192.168.0.9", "HTTP_HOST": "fb-page-bot.haskhomelab.duckdns.org"}
        proxy_headers = {
            **self.browser_headers,
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "fb-page-bot.haskhomelab.duckdns.org",
        }
        self.assertEqual(self.client.get("/", headers=proxy_headers, environ_overrides=proxy_env).status_code, 200)

        write_headers = {
            **proxy_headers,
            "Origin": "https://fb-page-bot.haskhomelab.duckdns.org",
            "X-Requested-With": "XMLHttpRequest",
        }
        self.assertEqual(
            self.client.post("/api/clients/1/pause", headers=write_headers, environ_overrides=proxy_env).status_code,
            200,
        )
        wrong_origin = {**write_headers, "Origin": "https://attacker.example"}
        self.assertEqual(
            self.client.post("/api/clients/1/pause", headers=wrong_origin, environ_overrides=proxy_env).status_code,
            403,
        )

        insecure_proxy = {**proxy_headers, "X-Forwarded-Proto": "http"}
        self.assertEqual(self.client.get("/", headers=insecure_proxy, environ_overrides=proxy_env).status_code, 403)
        wrong_host = {**proxy_headers, "X-Forwarded-Host": "attacker.example"}
        self.assertEqual(self.client.get("/", headers=wrong_host, environ_overrides=proxy_env).status_code, 403)
        spoofed_proxy = {"REMOTE_ADDR": "192.168.0.129", "HTTP_HOST": "fb-page-bot.haskhomelab.duckdns.org"}
        self.assertEqual(self.client.get("/", headers=proxy_headers, environ_overrides=spoofed_proxy).status_code, 403)

    def test_machine_key_is_limited_to_n8n_routes(self):
        self.assertEqual(self.client.get("/api/clients", headers=self.machine_headers).status_code, 200)
        self.assertEqual(self.client.post("/api/clients/1/post", headers=self.machine_headers).status_code, 200)
        self.assertEqual(self.client.post("/api/clients/1/generate-video", headers=self.machine_headers).status_code, 200)
        self.assertEqual(self.client.post("/api/trend-candidates/ingest", headers=self.machine_headers).status_code, 200)
        # A valid service key cannot call unrelated account/client mutations.
        self.assertEqual(self.client.post("/api/clients/1/pause", headers=self.machine_headers).status_code, 401)

    def test_browser_auth_fails_closed_when_password_file_is_missing_or_not_private(self):
        self.password_path.unlink()
        missing = self.client.get("/", headers=self.browser_headers)
        self.assertEqual(missing.status_code, 503)

        save_dashboard_credentials(
            "test-admin", "synthetic-local-password-long-enough", self.password_path
        )
        self.password_path.chmod(0o644)
        unsafe = self.client.get("/", headers=self.browser_headers)
        self.assertEqual(unsafe.status_code, 503)

    def test_password_setup_stores_a_hash_and_private_file(self):
        raw = self.password_path.read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual(data["username"], "test-admin")
        self.assertNotIn("synthetic-local-password-long-enough", raw)
        self.assertEqual(self.password_path.stat().st_mode & 0o777, 0o600)

    def test_machine_client_projection_removes_secrets_and_preserves_scheduler_fields(self):
        projected = project_machine_clients([
            {
                "id": 7, "name": "Example Page", "active": True, "paused": False,
                "page_token": "must-not-escape", "user_token": "must-not-escape",
                "ai_api_key": "must-not-escape", "brand_style": {"tone": "secret"},
            }
        ])
        self.assertEqual(projected, [{"id": 7, "name": "Example Page", "active": True, "paused": False}])
        self.assertNotIn("must-not-escape", json.dumps(projected))

    def test_machine_publish_policy_allows_only_active_unpaused_clients(self):
        self.assertTrue(machine_client_is_publishable({"active": True, "paused": False}))
        self.assertFalse(machine_client_is_publishable({"active": False, "paused": False}))
        self.assertFalse(machine_client_is_publishable({"active": True, "paused": True}))
        self.assertFalse(machine_client_is_publishable({"active": True}))
        self.assertFalse(machine_client_is_publishable(None))


if __name__ == "__main__":
    unittest.main()
