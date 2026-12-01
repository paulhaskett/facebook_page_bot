"""Isolated SQLite tests for durable, review-only trend candidate storage.

Fixtures use a temporary database so tests cannot write to dashboard.db or
change the currently active Facebook posting pool.
"""

import os
import tempfile
import unittest
from datetime import datetime, timezone

import database
from trend_candidate_store import (
    EXPECTED_FEED_URL,
    ensure_trend_candidate_table,
    ingest_trend_digest,
    list_trend_candidates,
    review_trend_candidate,
    ReviewStateConflict,
)


class TrendCandidateStoreTests(unittest.TestCase):
    """Cover ingestion validation, deduplication, and preserved review state."""

    def setUp(self):
        self.temp_db = tempfile.NamedTemporaryFile(
            dir=os.environ.get("TMPDIR"), suffix=".sqlite", delete=False
        )
        self.temp_db.close()
        self.original_db_path = database.DB_PATH
        database.DB_PATH = self.temp_db.name
        ensure_trend_candidate_table()

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        os.unlink(self.temp_db.name)

    @staticmethod
    def make_item(topic, status="potential_fit_needs_review"):
        """Create a minimal valid classifier result for one trend topic."""
        return {
            "topic": topic,
            "status": status,
            "matched_terms": ["website"] if status == "potential_fit_needs_review" else [],
            "approximate_search_interest": "2,000+",
            "trend_published_at": "Wed, 18 Nov 2026 05:10:00 -0800",
            "news_context": [
                {"title": "Example report", "source": "Example News", "url": "https://example.com/story"}
            ],
            "source": "Google Trends Trending Now RSS (United Kingdom)",
            "source_feed_url": EXPECTED_FEED_URL,
            "source_page_url": "https://trends.google.com/trending?geo=GB",
            "editorial_note": "Verify context; human review required.",
        }

    def make_digest(self, potential=None, unmatched=None, **overrides):
        """Return a valid digest with an override hook for negative cases."""
        digest = {
            "report_type": "review_only_trend_digest",
            "client_id": 1,
            "client": "PDH Web Development",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "source_feed_url": EXPECTED_FEED_URL,
            "publishing_enabled": False,
            "potential_fits": potential or [],
            "unmatched_trends": unmatched or [],
        }
        digest.update(overrides)
        return digest

    def test_ingests_relevant_and_unmatched_items_with_distinct_review_states(self):
        digest = self.make_digest(
            potential=[self.make_item("website security for small businesses")],
            unmatched=[self.make_item("celebrity news", "unmatched_context_only")],
        )
        result = ingest_trend_digest(digest)
        items = list_trend_candidates(1)

        self.assertEqual(result, {"inserted": 2, "updated": 0, "total": 2})
        self.assertEqual(len(items), 2)
        by_topic = {item["topic"]: item for item in items}
        self.assertEqual(by_topic["website security for small businesses"]["review_state"], "pending_review")
        self.assertEqual(by_topic["celebrity news"]["review_state"], "context_only")
        self.assertEqual(by_topic["website security for small businesses"]["matched_terms"], ["website"])
        self.assertEqual(by_topic["website security for small businesses"]["news_context"][0]["source"], "Example News")

    def test_existing_review_table_migrates_audit_fields_without_resetting_state(self):
        db = database.get_db()
        db.execute("DROP TABLE trend_candidates")
        db.execute(
            "CREATE TABLE trend_candidates (id INTEGER PRIMARY KEY, client_id INTEGER NOT NULL, "
            "last_seen_at TEXT NOT NULL, review_state TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO trend_candidates (id, client_id, last_seen_at, review_state) "
            "VALUES (1, 1, '2026-11-18T12:00:00Z', 'context_only')"
        )
        db.commit()
        db.close()

        ensure_trend_candidate_table()
        db = database.get_db()
        columns = {row["name"] for row in db.execute("PRAGMA table_info(trend_candidates)")}
        row = db.execute("SELECT review_state, reviewed_at, reviewed_by FROM trend_candidates WHERE id = 1").fetchone()
        db.close()
        self.assertTrue({"reviewed_at", "reviewed_by"}.issubset(columns))
        self.assertEqual(row["review_state"], "context_only")
        self.assertEqual(row["reviewed_at"], "")
        self.assertEqual(row["reviewed_by"], "")

    def test_repeated_topic_updates_latest_evidence_without_resetting_review_state(self):
        item = self.make_item("Website security")
        ingest_trend_digest(self.make_digest(potential=[item]))
        db = database.get_db()
        db.execute(
            "UPDATE trend_candidates SET review_state = ?, reviewed_at = ?, reviewed_by = ? WHERE topic_key = ?",
            ("selected_for_drafting", "2026-11-18T13:00:00.000Z", "reviewer", "website security"),
        )
        db.commit()
        db.close()

        later = self.make_digest(
            potential=[self.make_item("  WEBSITE   SECURITY  ")]
        )
        result = ingest_trend_digest(later)
        current = list_trend_candidates(1)[0]

        self.assertEqual(result, {"inserted": 0, "updated": 1, "total": 1})
        self.assertEqual(current["seen_count"], 2)
        self.assertEqual(current["review_state"], "selected_for_drafting")
        self.assertEqual(current["reviewed_at"], "2026-11-18T13:00:00.000Z")
        self.assertEqual(current["reviewed_by"], "reviewer")
        self.assertEqual(current["topic"], "WEBSITE   SECURITY")

    def test_refuses_digests_that_could_publish_or_target_another_client(self):
        valid = self.make_digest(potential=[self.make_item("website security")])
        with self.assertRaisesRegex(ValueError, "Publishing must remain disabled"):
            ingest_trend_digest({**valid, "publishing_enabled": True})
        with self.assertRaisesRegex(ValueError, "not configured for this client"):
            ingest_trend_digest({**valid, "client_id": 3})
        self.assertEqual(list_trend_candidates(1), [])

    def test_rejects_non_google_sources_and_non_https_context_urls(self):
        bad_source = self.make_digest(
            potential=[{**self.make_item("website security"), "source_feed_url": "https://bad.example/rss"}]
        )
        with self.assertRaisesRegex(ValueError, "does not match the configured UK feed"):
            ingest_trend_digest(bad_source)

        bad_page = self.make_digest(
            potential=[{**self.make_item("website security"), "source_page_url": "http://trends.google.com/trending"}]
        )
        with self.assertRaisesRegex(ValueError, "Trend page URL must use"):
            ingest_trend_digest(bad_page)

    def test_rejects_naive_timestamps_and_sorts_mixed_offsets_in_utc(self):
        first = self.make_digest(potential=[self.make_item("Older topic")], observed_at="2026-11-18T11:30:00Z")
        second = self.make_digest(
            potential=[self.make_item("Newer topic")],
            observed_at="2026-11-18T14:00:00+01:00",
        )
        ingest_trend_digest(first)
        ingest_trend_digest(second)
        ordered = list_trend_candidates(1)
        self.assertEqual(ordered[0]["topic"], "Newer topic")
        self.assertEqual(ordered[0]["last_seen_at"], "2026-11-18T13:00:00.000Z")

        naive = self.make_digest(potential=[self.make_item("Naive time")], observed_at="2026-11-18T13:00:00")
        with self.assertRaisesRegex(ValueError, "must include a time zone"):
            ingest_trend_digest(naive)

    def test_review_decisions_are_audited_idempotent_and_reopenable(self):
        ingest_trend_digest(self.make_digest(
            potential=[self.make_item("small business website security")],
            unmatched=[self.make_item("celebrity news", "unmatched_context_only")],
        ))
        items = list_trend_candidates(1)
        candidate_id = next(item["id"] for item in items if item["relevance_status"] == "potential_fit_needs_review")

        selected = review_trend_candidate(
            1, candidate_id, "approve", "test-admin", "2026-11-18T13:00:00Z"
        )
        self.assertTrue(selected["changed"])
        self.assertEqual(selected["item"]["review_state"], "selected_for_drafting")
        self.assertEqual(selected["item"]["reviewed_at"], "2026-11-18T13:00:00.000Z")
        self.assertEqual(selected["item"]["reviewed_by"], "test-admin")

        repeated = review_trend_candidate(
            1, candidate_id, "approve", "test-admin", "2026-11-18T14:00:00Z"
        )
        self.assertFalse(repeated["changed"])
        self.assertEqual(repeated["item"]["reviewed_at"], "2026-11-18T13:00:00.000Z")

        reopened_for_edit = review_trend_candidate(
            1, candidate_id, "reopen", "test-admin", "2026-11-18T14:03:00Z"
        )
        self.assertEqual(reopened_for_edit["item"]["review_state"], "pending_review")
        dismissed = review_trend_candidate(
            1, candidate_id, "reject", "test-admin", "2026-11-18T14:05:00Z"
        )
        self.assertEqual(dismissed["item"]["review_state"], "dismissed")
        reopened = review_trend_candidate(
            1, candidate_id, "reopen", "test-admin", "2026-11-18T14:10:00Z"
        )
        self.assertEqual(reopened["item"]["review_state"], "pending_review")
        self.assertEqual(reopened["item"]["reviewed_by"], "test-admin")

    def test_context_only_items_cannot_be_approved_or_rejected(self):
        ingest_trend_digest(self.make_digest(
            unmatched=[self.make_item("unrelated popular topic", "unmatched_context_only")]
        ))
        item = list_trend_candidates(1)[0]
        for decision in ("approve", "reject"):
            with self.subTest(decision=decision):
                with self.assertRaises(ReviewStateConflict):
                    review_trend_candidate(1, item["id"], decision, "test-admin")
        self.assertEqual(list_trend_candidates(1)[0]["review_state"], "context_only")

    def test_review_validates_client_candidate_decision_and_reviewer(self):
        with self.assertRaisesRegex(ValueError, "not configured for this client"):
            review_trend_candidate(3, 1, "approve", "test-admin")
        with self.assertRaisesRegex(ValueError, "decision is not recognized"):
            review_trend_candidate(1, 1, "publish", "test-admin")
        with self.assertRaisesRegex(ValueError, "reviewer is required"):
            review_trend_candidate(1, 1, "approve", "")
        self.assertIsNone(review_trend_candidate(1, 999, "approve", "test-admin"))

    def test_clamps_list_limit_and_rejects_empty_topic(self):
        with self.assertRaisesRegex(ValueError, "Trend topic must be non-empty"):
            ingest_trend_digest(self.make_digest(potential=[self.make_item(" ")]))
        self.assertEqual(list_trend_candidates(1, limit=0), [])
        with self.assertRaisesRegex(ValueError, "not configured for this client"):
            list_trend_candidates(3)


if __name__ == "__main__":
    unittest.main()
