"""Persistent, deduplicated storage for review-only Facebook trend digests.

This module owns the SQLite schema and validation for trend research records.
It never publishes posts or adds content to the active content pool. The
classifier's `publishing_enabled` flag must remain false before any item is
stored, and review state is kept separate from trend relevance.
"""

import json
import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse

import database

SUPPORTED_CLIENT_ID = 1
MAX_ITEMS_PER_DIGEST = 100
MAX_TOPIC_LENGTH = 300
MAX_NEWS_ITEMS = 5
MAX_NEWS_JSON_CHARS = 6000
EXPECTED_FEED_URL = "https://trends.google.com/trending/rss?geo=GB"
ALLOWED_RELEVANCE = {"potential_fit_needs_review", "unmatched_context_only"}
ALLOWED_REVIEW_DECISIONS = {"approve", "reject", "reopen"}
REVIEW_TARGET_STATES = {
    "approve": "selected_for_drafting",
    "reject": "dismissed",
    "reopen": "pending_review",
}


class ReviewStateConflict(Exception):
    """Raised when a requested review transition violates the editorial gate."""


def ensure_trend_candidate_table():
    """Create the trend table and uniqueness index if they are not present."""
    db = database.get_db()
    try:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS trend_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL,
                topic_key TEXT NOT NULL,
                topic TEXT NOT NULL,
                relevance_status TEXT NOT NULL,
                review_state TEXT NOT NULL CHECK (review_state IN (
                    'pending_review', 'context_only', 'selected_for_drafting', 'dismissed'
                )),
                reviewed_at TEXT NOT NULL DEFAULT '',
                reviewed_by TEXT NOT NULL DEFAULT '',
                matched_terms_json TEXT NOT NULL DEFAULT '[]',
                approximate_search_interest TEXT DEFAULT '',
                trend_published_at TEXT DEFAULT '',
                news_context_json TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL,
                source_feed_url TEXT NOT NULL,
                source_page_url TEXT NOT NULL,
                editorial_note TEXT DEFAULT '',
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                seen_count INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (client_id) REFERENCES clients(id),
                UNIQUE (client_id, topic_key)
            )
            """
        )
        columns = {row["name"] for row in db.execute("PRAGMA table_info(trend_candidates)").fetchall()}
        if "reviewed_at" not in columns:
            db.execute("ALTER TABLE trend_candidates ADD COLUMN reviewed_at TEXT NOT NULL DEFAULT ''")
        if "reviewed_by" not in columns:
            db.execute("ALTER TABLE trend_candidates ADD COLUMN reviewed_by TEXT NOT NULL DEFAULT ''")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_trend_candidates_client_last_seen "
            "ON trend_candidates(client_id, last_seen_at DESC)"
        )
        db.commit()
    finally:
        db.close()


def _normalise_topic_key(topic):
    """Return a stable deduplication key while retaining original display text."""
    normalized = unicodedata.normalize("NFKC", topic).casefold()
    return re.sub(r"\s+", " ", normalized).strip()


def _validate_timestamp(value):
    """Normalize an ISO timestamp to fixed-width UTC for stable sorting."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Digest timestamp is required")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("Digest timestamp must be ISO-8601") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Digest timestamp must include a time zone")
    normalized = parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds")
    return normalized.replace("+00:00", "Z")


def _clean_news_context(value):
    """Keep bounded, typed article context and discard non-HTTPS links."""
    if not isinstance(value, list) or len(value) > MAX_NEWS_ITEMS:
        raise ValueError("News context must be a short list")
    stories = []
    for story in value:
        if not isinstance(story, dict):
            continue
        title = str(story.get("title") or "").strip()[:MAX_TOPIC_LENGTH]
        source = str(story.get("source") or "").strip()[:160]
        raw_url = str(story.get("url") or "").strip()[:2048]
        parsed = urlparse(raw_url)
        url = raw_url if parsed.scheme == "https" and parsed.netloc else ""
        if title or source or url:
            stories.append({"title": title, "source": source, "url": url})
    encoded = json.dumps(stories, ensure_ascii=False)
    if len(encoded) > MAX_NEWS_JSON_CHARS:
        raise ValueError("News context is too large")
    return encoded


def _prepare_trend(item, observed_at):
    """Validate one classifier item and produce database-ready values."""
    if not isinstance(item, dict):
        raise ValueError("Trend items must be objects")
    topic = str(item.get("topic") or "").strip()
    if not topic or len(topic) > MAX_TOPIC_LENGTH:
        raise ValueError("Trend topic must be non-empty and within the size limit")
    relevance = item.get("status")
    if relevance not in ALLOWED_RELEVANCE:
        raise ValueError("Trend relevance status is not recognized")

    matched_terms = item.get("matched_terms", [])
    if not isinstance(matched_terms, list) or len(matched_terms) > 30:
        raise ValueError("Matched terms must be a short list")
    matched_terms = [str(term).strip()[:100] for term in matched_terms if str(term).strip()]

    source = str(item.get("source") or "").strip()[:160]
    feed_url = str(item.get("source_feed_url") or "").strip()
    page_url = str(item.get("source_page_url") or "").strip()
    if feed_url != EXPECTED_FEED_URL or not source:
        raise ValueError("Trend source does not match the configured UK feed")
    if urlparse(page_url).scheme != "https" or urlparse(page_url).netloc != "trends.google.com":
        raise ValueError("Trend page URL must use the Google Trends HTTPS domain")

    # Unmatched topics remain context-only; no downstream status can make them publishable.
    review_state = "pending_review" if relevance == "potential_fit_needs_review" else "context_only"
    return {
        "topic_key": _normalise_topic_key(topic),
        "topic": topic,
        "relevance_status": relevance,
        "review_state": review_state,
        "matched_terms_json": json.dumps(matched_terms, ensure_ascii=False),
        "approximate_search_interest": str(item.get("approximate_search_interest") or "")[:80],
        "trend_published_at": str(item.get("trend_published_at") or "")[:120],
        "news_context_json": _clean_news_context(item.get("news_context", [])),
        "source": source,
        "source_feed_url": feed_url,
        "source_page_url": page_url,
        "editorial_note": str(item.get("editorial_note") or "")[:1000],
        "first_seen_at": observed_at,
        "last_seen_at": observed_at,
    }


def ingest_trend_digest(digest):
    """Persist one classifier digest; update repeated topics without resetting review.

    Args:
        digest: JSON object from the n8n classifier Code node.

    Returns:
        Counts of newly inserted and previously seen topics.

    Raises:
        ValueError: If the digest is not the expected review-only PDH UK feed.
    """
    if not isinstance(digest, dict):
        raise ValueError("Digest body must be an object")
    if digest.get("report_type") != "review_only_trend_digest":
        raise ValueError("Unsupported digest type")
    if digest.get("publishing_enabled") is not False:
        raise ValueError("Publishing must remain disabled for trend digests")
    if digest.get("client_id") != SUPPORTED_CLIENT_ID:
        raise ValueError("Digest is not configured for this client")
    if digest.get("source_feed_url") != EXPECTED_FEED_URL:
        raise ValueError("Digest source is not the configured UK feed")

    observed_at = _validate_timestamp(digest.get("observed_at"))
    potential = digest.get("potential_fits", [])
    unmatched = digest.get("unmatched_trends", [])
    if not isinstance(potential, list) or not isinstance(unmatched, list):
        raise ValueError("Digest trend groups must be lists")
    if len(potential) + len(unmatched) > MAX_ITEMS_PER_DIGEST:
        raise ValueError("Digest contains too many trend items")

    items = []
    for expected, group in (
        ("potential_fit_needs_review", potential),
        ("unmatched_context_only", unmatched),
    ):
        for item in group:
            if not isinstance(item, dict):
                raise ValueError("Trend items must be objects")
            if item.get("status") != expected:
                raise ValueError("Trend item status does not match its digest group")
            items.append(_prepare_trend(item, observed_at))

    ensure_trend_candidate_table()
    db = database.get_db()
    inserted = 0
    updated = 0
    try:
        db.execute("BEGIN IMMEDIATE")
        for item in items:
            existing = db.execute(
                "SELECT id FROM trend_candidates WHERE client_id = ? AND topic_key = ?",
                (SUPPORTED_CLIENT_ID, item["topic_key"]),
            ).fetchone()
            if existing:
                db.execute(
                    """
                    UPDATE trend_candidates SET
                        topic = ?, relevance_status = ?, matched_terms_json = ?,
                        approximate_search_interest = ?, trend_published_at = ?,
                        news_context_json = ?, source = ?, source_feed_url = ?,
                        source_page_url = ?, editorial_note = ?, last_seen_at = ?,
                        seen_count = seen_count + 1
                    WHERE id = ?
                    """,
                    (
                        item["topic"], item["relevance_status"], item["matched_terms_json"],
                        item["approximate_search_interest"], item["trend_published_at"],
                        item["news_context_json"], item["source"], item["source_feed_url"],
                        item["source_page_url"], item["editorial_note"], item["last_seen_at"],
                        existing["id"],
                    ),
                )
                updated += 1
            else:
                fields = ", ".join(item.keys())
                placeholders = ", ".join("?" for _ in item)
                db.execute(
                    f"INSERT INTO trend_candidates (client_id, {fields}, seen_count) "
                    f"VALUES (?, {placeholders}, 1)",
                    (SUPPORTED_CLIENT_ID, *item.values()),
                )
                inserted += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return {"inserted": inserted, "updated": updated, "total": len(items)}


def _decode_candidate_row(row):
    """Decode JSON-backed fields from a trend candidate database row."""
    item = dict(row)
    item["matched_terms"] = json.loads(item.pop("matched_terms_json"))
    item["news_context"] = json.loads(item.pop("news_context_json"))
    return item


def list_trend_candidates(client_id, limit=30):
    """Return recent, source-attributed trend records for the supported client."""
    if client_id != SUPPORTED_CLIENT_ID:
        raise ValueError("Trend candidates are not configured for this client")
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 30
    limit = max(1, min(limit, 100))

    ensure_trend_candidate_table()
    db = database.get_db()
    try:
        rows = db.execute(
            """
            SELECT id, client_id, topic, relevance_status, review_state,
                   reviewed_at, reviewed_by, matched_terms_json, approximate_search_interest,
                   trend_published_at, news_context_json, source, source_feed_url,
                   source_page_url, editorial_note, first_seen_at, last_seen_at,
                   seen_count
            FROM trend_candidates
            WHERE client_id = ?
            ORDER BY last_seen_at DESC, id DESC
            LIMIT ?
            """,
            (client_id, limit),
        ).fetchall()
        return [_decode_candidate_row(row) for row in rows]
    finally:
        db.close()


def review_trend_candidate(client_id, candidate_id, decision, reviewed_by, reviewed_at=None):
    """Apply an audited editorial transition and return the persisted record.

    Approval only selects a potential-fit item for future drafting; this function
    never creates a draft, writes to a content pool, or publishes a post.
    """
    if client_id != SUPPORTED_CLIENT_ID:
        raise ValueError("Trend candidates are not configured for this client")
    try:
        candidate_id = int(candidate_id)
    except (TypeError, ValueError):
        raise ValueError("Candidate id must be an integer") from None
    if candidate_id < 1:
        raise ValueError("Candidate id must be positive")

    decision = str(decision or "").strip().lower()
    if decision not in ALLOWED_REVIEW_DECISIONS:
        raise ValueError("Review decision is not recognized")
    reviewer = str(reviewed_by or "").strip()
    if not reviewer or len(reviewer) > 64 or any(ord(char) < 32 for char in reviewer):
        raise ValueError("A valid reviewer is required")
    if reviewed_at is None:
        reviewed_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    reviewed_at = _validate_timestamp(reviewed_at)

    ensure_trend_candidate_table()
    db = database.get_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """
            SELECT id, client_id, topic, relevance_status, review_state,
                   reviewed_at, reviewed_by, matched_terms_json,
                   approximate_search_interest, trend_published_at,
                   news_context_json, source, source_feed_url, source_page_url,
                   editorial_note, first_seen_at, last_seen_at, seen_count
            FROM trend_candidates WHERE id = ? AND client_id = ?
            """,
            (candidate_id, client_id),
        ).fetchone()
        if row is None:
            db.rollback()
            return None

        if row["relevance_status"] != "potential_fit_needs_review":
            raise ReviewStateConflict("Context-only trends cannot be approved or rejected")

        current_state = row["review_state"]
        target_state = REVIEW_TARGET_STATES[decision]
        if current_state == target_state:
            db.commit()
            return {"changed": False, "item": _decode_candidate_row(row)}

        allowed_sources = {
            "approve": {"pending_review"},
            "reject": {"pending_review"},
            "reopen": {"selected_for_drafting", "dismissed", "context_only"},
        }
        if current_state not in allowed_sources[decision]:
            raise ReviewStateConflict("Reopen a reviewed item before changing its decision")

        db.execute(
            """UPDATE trend_candidates
               SET review_state = ?, reviewed_at = ?, reviewed_by = ?
               WHERE id = ? AND client_id = ?""",
            (target_state, reviewed_at, reviewer, candidate_id, client_id),
        )
        readback = db.execute(
            """
            SELECT id, client_id, topic, relevance_status, review_state,
                   reviewed_at, reviewed_by, matched_terms_json,
                   approximate_search_interest, trend_published_at,
                   news_context_json, source, source_feed_url, source_page_url,
                   editorial_note, first_seen_at, last_seen_at, seen_count
            FROM trend_candidates WHERE id = ? AND client_id = ?
            """,
            (candidate_id, client_id),
        ).fetchone()
        if readback is None or readback["review_state"] != target_state:
            raise RuntimeError("Review state failed read-back verification")
        db.commit()
        return {"changed": True, "item": _decode_candidate_row(readback)}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
