"""Authenticated n8n ingestion and browser review API for trend digests.

The machine credential can only ingest review-only digests. Browser review
writes require Basic Auth and CSRF; they update editorial state only and never
create drafts, change the content pool, or publish posts.
"""

import hmac

from flask import Blueprint, current_app, g, jsonify, request

from dashboard_auth import DEFAULT_MACHINE_KEY_FILE, read_private_file
from trend_candidate_store import (
    ReviewStateConflict, ingest_trend_digest, list_trend_candidates,
    review_trend_candidate,
)

trend_candidates_bp = Blueprint("trend_candidates", __name__)
DEFAULT_INGEST_KEY_FILE = DEFAULT_MACHINE_KEY_FILE
INGEST_KEY_HEADER = "X-Trend-Ingest-Key"


def _read_ingest_key():
    """Read the local write key using the shared private-file policy."""
    key_path = current_app.config.get("TREND_INGEST_KEY_FILE", DEFAULT_INGEST_KEY_FILE)
    key = read_private_file(key_path)
    return key if len(key) >= 32 else ""


def _authorized_ingestion_request():
    """Use constant-time comparison for the n8n-only ingestion credential."""
    expected = _read_ingest_key()
    supplied = request.headers.get(INGEST_KEY_HEADER, "")
    return bool(expected and supplied and hmac.compare_digest(supplied, expected))


@trend_candidates_bp.route("/api/trend-candidates/ingest", methods=["POST"])
def ingest_digest_route():
    """Persist a review-only n8n digest; never create publishable content."""
    if not _read_ingest_key():
        return jsonify({"error": "Trend ingestion is not configured"}), 503
    if not _authorized_ingestion_request():
        return jsonify({"error": "Unauthorized"}), 401
    if not request.is_json:
        return jsonify({"error": "JSON request body required"}), 415

    digest = request.get_json(silent=True)
    if not isinstance(digest, dict):
        return jsonify({"error": "Invalid trend digest"}), 400
    try:
        result = ingest_trend_digest(digest)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception:
        current_app.logger.exception("Trend digest ingestion failed")
        return jsonify({"error": "Trend digest could not be stored"}), 500
    return jsonify({"status": "stored", **result}), 201


@trend_candidates_bp.route("/api/clients/<int:client_id>/trend-candidates", methods=["GET"])
def get_client_trend_candidates(client_id):
    """Return read-only recent candidates for the explicitly supported client."""
    try:
        limit = request.args.get("limit", default=30, type=int)
        items = list_trend_candidates(client_id, limit)
    except ValueError:
        return jsonify({"error": "Trend candidates are not configured for this client"}), 404
    except Exception:
        current_app.logger.exception("Trend candidate read failed")
        return jsonify({"error": "Trend candidates are temporarily unavailable"}), 503
    return jsonify({"client_id": client_id, "count": len(items), "items": items})


@trend_candidates_bp.route(
    "/api/clients/<int:client_id>/trend-candidates/<int:candidate_id>/review",
    methods=["POST"],
)
def review_client_trend_candidate(client_id, candidate_id):
    """Save a CSRF-protected editorial decision; never draft or publish content."""
    if getattr(g, "dashboard_auth_mode", None) != "browser":
        return jsonify({"error": "Browser authentication required"}), 401
    if not request.is_json:
        return jsonify({"error": "JSON request body required"}), 415
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"decision"}:
        return jsonify({"error": "Provide only a review decision"}), 400

    try:
        result = review_trend_candidate(
            client_id=client_id,
            candidate_id=candidate_id,
            decision=payload["decision"],
            reviewed_by=g.dashboard_user,
        )
    except ReviewStateConflict as error:
        return jsonify({"error": str(error)}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception:
        current_app.logger.exception("Trend candidate review failed")
        return jsonify({"error": "Trend candidate review could not be saved"}), 500

    if result is None:
        return jsonify({"error": "Trend candidate not found"}), 404
    return jsonify({
        "status": "updated" if result["changed"] else "unchanged",
        "item": result["item"],
    })
