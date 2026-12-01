"""Regression tests for strict recent-post exclusion in content selection.

The posting engine must not recycle a finite template when every candidate was
posted recently. Returning no candidate is safer than publishing a duplicate.
"""

import unittest
from unittest.mock import patch

import personality
import run_client


class DuplicatePreventionTests(unittest.TestCase):
    """Verify weighted selection honors the recent-message exclusion list."""

    def setUp(self):
        """Provide a small controlled candidate pool for each test."""
        self.candidates = [
            {"message": "First post", "type": "engagement"},
            {"message": "Second post", "type": "engagement"},
        ]
        self.weights_patch = patch.object(
            personality,
            "get_content_weights",
            return_value={"engagement": 1},
        )
        self.content_patch = patch.object(
            personality,
            "get_content_for_personality",
            side_effect=lambda _personality_id, _content_type: self.candidates,
        )
        self.weights_patch.start()
        self.content_patch.start()
        self.addCleanup(self.weights_patch.stop)
        self.addCleanup(self.content_patch.stop)

    def test_picker_returns_none_when_every_candidate_is_recent(self):
        """Exhausted templates must stop posting instead of silently repeating."""
        result = personality.pick_content_weighted(
            1, recent_messages=["First post", "Second post"]
        )
        self.assertIsNone(result)

    def test_picker_selects_a_candidate_not_in_recent_history(self):
        """Fresh content remains selectable when another candidate was used."""
        result = personality.pick_content_weighted(
            1, recent_messages=["First post"]
        )
        self.assertEqual(result["message"], "Second post")

    def test_recent_filter_normalizes_case_and_whitespace(self):
        """Formatting-only variations must not bypass duplicate protection."""
        candidates = [
            {"message": "  Same   post\ntext ", "type": "story"},
            {"message": "A different post", "type": "story"},
        ]
        result = personality.exclude_recent_content(
            candidates, recent_messages=["same post text"]
        )
        self.assertEqual([item["message"] for item in result], ["A different post"])

    def test_recent_filter_rejects_empty_messages(self):
        """Empty text cannot be treated as a unique publishable candidate."""
        candidates = [
            {"message": "", "type": "story"},
            {"message": None, "type": "story"},
            {"message": "Useful post", "type": "story"},
        ]
        result = personality.exclude_recent_content(candidates)
        self.assertEqual([item["message"] for item in result], ["Useful post"])

    def test_unweighted_picker_returns_none_when_every_candidate_is_recent(self):
        """The unweighted picker follows the same strict exhaustion contract."""
        result = personality.pick_content(
            1, recent_messages=["First post", "Second post"]
        )
        self.assertIsNone(result)

    def test_client_pool_returns_none_when_every_item_was_recently_used(self):
        """An exhausted enabled pool must not fall through to an old item."""
        pool = [
            {"content_type": "story", "message": f"Pool post {index}"}
            for index in range(3)
        ]
        with patch.object(run_client, "get_content_pools", return_value=pool):
            result = run_client.pick_client_content(
                1, 1, recent_messages=[item["message"] for item in pool]
            )
        self.assertIsNone(result)

    def test_do_post_skips_without_calling_facebook_when_no_fresh_content(self):
        """Exhausted content must stop before any Facebook publish request."""
        client = {
            "name": "Test Page",
            "active": True,
            "paused": False,
            "personality_id": 1,
            "page_id": "page-id",
            "page_token": "not-a-real-token",
        }
        with (
            patch.object(run_client, "get_client", return_value=client),
            patch.object(run_client, "get_recent_posts", return_value=[]),
            patch.object(run_client, "pick_client_content", return_value=None),
            patch.object(run_client, "log_post_attempt") as log_attempt,
            patch.object(run_client.requests, "post") as facebook_post,
        ):
            result = run_client.do_post(1)
        self.assertIsNone(result)
        log_attempt.assert_called_once_with(
            1, "image", "skipped", "No fresh content in recent-history window"
        )
        facebook_post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
