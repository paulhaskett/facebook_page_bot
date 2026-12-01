"""Route-level tests for the n8n machine API without external publishing.

The dashboard is imported against an isolated temporary SQLite database and
posting/video functions are replaced with harmless mocks before any request.
"""

import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import database
import post_lock


class DashboardMachineApiTests(unittest.TestCase):
    """Exercise the actual Flask routes with a synthetic machine credential."""

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        database.DB_PATH = str(Path(cls.temp_dir.name) / "isolated-dashboard.db")
        import app as dashboard_module
        cls.dashboard = dashboard_module

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def setUp(self):
        self.key_file = Path(self.temp_dir.name) / "machine-api.key"
        self.key_file.write_text("test-service-key-0123456789abcdefghijkl", encoding="utf-8")
        self.key_file.chmod(0o600)
        self.dashboard.app.config.update(
            TESTING=True,
            MACHINE_API_KEY_FILE=str(self.key_file),
            DASHBOARD_AUTH_FILE=str(Path(self.temp_dir.name) / "unset-password-config.json"),
        )
        self.client = self.dashboard.app.test_client()
        self.headers = {"X-Trend-Ingest-Key": "test-service-key-0123456789abcdefghijkl"}

    def test_machine_client_list_exposes_only_scheduler_fields(self):
        fixture = [{
            "id": 7, "name": "Mock Page", "active": True, "paused": False,
            "page_token": "never-return-this", "user_token": "never-return-this",
            "ai_api_key": "never-return-this", "post_settings": {"secret": "no"},
        }]
        with patch.object(self.dashboard, "get_clients", return_value=fixture):
            response = self.client.get("/api/clients", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), [{"id": 7, "name": "Mock Page", "active": True, "paused": False}])
        self.assertNotIn("never-return-this", response.get_data(as_text=True))

    def test_machine_post_rejects_paused_or_inactive_clients_before_publishing(self):
        for client_record in (
            {"id": 8, "active": False, "paused": False},
            {"id": 8, "active": True, "paused": True},
            {"id": 8, "active": True},
            None,
        ):
            with self.subTest(client=client_record):
                with patch.object(self.dashboard, "get_client", return_value=client_record), \
                     patch.object(self.dashboard, "client_do_post") as post:
                    response = self.client.post("/api/clients/8/post", headers=self.headers)
                self.assertEqual(response.status_code, 403)
                post.assert_not_called()

    def test_machine_post_allows_only_currently_active_unpaused_client(self):
        with patch.object(self.dashboard, "get_client", return_value={"id": 8, "active": True, "paused": False}), \
             patch.object(self.dashboard, "client_do_post", return_value="mock-post-id") as post:
            response = self.client.post("/api/clients/8/post", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "posted")
        post.assert_called_once_with(8)

    def test_machine_post_returns_conflict_when_client_lock_is_busy(self):
        with patch.object(self.dashboard, "get_client", return_value={"id": 8, "active": True, "paused": False}), \
             patch.object(self.dashboard, "client_do_post", side_effect=post_lock.PostAlreadyInProgress("busy")) as post:
            response = self.client.post("/api/clients/8/post", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["code"], "post_in_progress")
        post.assert_called_once_with(8)

    def test_machine_publish_routes_fail_closed_when_lock_is_unavailable(self):
        active_client = {"id": 8, "active": True, "paused": False}
        with patch.object(self.dashboard, "get_client", return_value=active_client), \
             patch.object(self.dashboard, "client_do_post", side_effect=post_lock.PostLockUnavailable("unsafe")) as post:
            response = self.client.post("/api/clients/8/post", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        post.assert_called_once_with(8)

        with patch.object(self.dashboard, "get_client", return_value=active_client), \
             patch.object(self.dashboard, "client_do_video_post", side_effect=post_lock.PostLockUnavailable("unsafe")) as video:
            response = self.client.post("/api/clients/8/generate-video", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        video.assert_called_once_with(8, dry_run=False)

    def test_machine_video_route_blocks_inactive_client_without_generating_or_posting(self):
        with patch.object(self.dashboard, "get_client", return_value={"id": 8, "active": False, "paused": False}):
            response = self.client.post("/api/clients/8/generate-video", headers=self.headers)
        self.assertEqual(response.status_code, 403)

    def test_machine_video_route_uses_lock_aware_publisher_for_eligible_client(self):
        with patch.object(self.dashboard, "get_client", return_value={"id": 8, "active": True, "paused": False}), \
             patch.object(self.dashboard, "client_do_video_post", return_value=("mock.mp4", "mock-id", None)) as generator:
            response = self.client.post("/api/clients/8/generate-video", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["fb_video_id"], "mock-id")
        generator.assert_called_once_with(8, dry_run=False)

    def test_machine_video_route_returns_conflict_when_client_lock_is_busy(self):
        with patch.object(self.dashboard, "get_client", return_value={"id": 8, "active": True, "paused": False}), \
             patch.object(self.dashboard, "client_do_video_post", side_effect=post_lock.PostAlreadyInProgress("busy")) as generator:
            response = self.client.post("/api/clients/8/generate-video", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["code"], "post_in_progress")
        generator.assert_called_once_with(8, dry_run=False)

    def test_manual_post_returns_conflict_without_calling_facebook_when_lock_is_busy(self):
        @contextmanager
        def busy_lock(_client_id):
            yield False

        with self.dashboard.app.test_request_context(
            "/api/clients/8/post-manual", method="POST", json={"message": "A useful test post"}
        ):
            with patch.object(self.dashboard, "sanitise_text", return_value="A useful test post"), \
                 patch.object(self.dashboard, "check_content_safety", return_value=(True, "")), \
                 patch.object(self.dashboard, "get_client", return_value={
                     "id": 8, "active": True, "paused": False,
                     "page_id": "test-page", "page_token": "fixture-only",
                 }), \
                 patch.object(self.dashboard, "client_post_lock", busy_lock), \
                 patch.object(self.dashboard, "secure_facebook_request") as facebook_post:
                response, status = self.dashboard.api_post_manual(8)
        self.assertEqual(status, 409)
        self.assertEqual(response.get_json()["code"], "post_in_progress")
        facebook_post.assert_not_called()

    def test_manual_post_returns_503_without_facebook_call_when_lock_is_unsafe(self):
        @contextmanager
        def unsafe_lock(_client_id):
            raise post_lock.PostLockUnavailable("unsafe lock storage")
            yield False

        with self.dashboard.app.test_request_context(
            "/api/clients/8/post-manual", method="POST", json={"message": "A useful test post"}
        ):
            with patch.object(self.dashboard, "sanitise_text", return_value="A useful test post"), \
                 patch.object(self.dashboard, "check_content_safety", return_value=(True, "")), \
                 patch.object(self.dashboard, "get_client", return_value={
                     "id": 8, "active": True, "paused": False,
                     "page_id": "test-page", "page_token": "fixture-only",
                 }), \
                 patch.object(self.dashboard, "client_post_lock", unsafe_lock), \
                 patch.object(self.dashboard, "secure_facebook_request") as facebook_post:
                response, status = self.dashboard.api_post_manual(8)
        self.assertEqual(status, 503)
        self.assertIn("safety lock", response.get_json()["error"])
        facebook_post.assert_not_called()

if __name__ == "__main__":
    unittest.main()
