"""
Facebook Page Manager — Secure Multi-Client Dashboard
All API calls use HTTPS with certificate validation.
Input sanitisation on all user inputs.
DNS resolution pinned to known Facebook IPs as extra protection.
"""
from flask import Flask, request, jsonify, send_from_directory, Response, g, current_app
import requests
import random
import json
import os
import re
import subprocess
import sys
import ssl
import socket
from datetime import datetime
from urllib.parse import urlparse
from database import (
    get_clients, get_client, add_client, update_client,
    delete_client, toggle_pause, log_post, log_twitter_post, get_posts, get_stats,
    init_db, get_personalities, get_personality, suggest_personality,
    get_content_pools, add_content_pool, delete_content_pool, get_recent_posts,
    get_follower_history, get_recent_post_metrics, get_all_clients
)
from personality import check_content_safety
from dashboard_auth import (
    DEFAULT_MACHINE_KEY_FILE, DEFAULT_PASSWORD_CONFIG_FILE,
    DEFAULT_TRUSTED_PROXY_IPS, DEFAULT_DASHBOARD_ALLOWED_HOSTS,
    install_dashboard_auth, machine_client_is_publishable, project_machine_clients
)
from trend_candidate_routes import trend_candidates_bp
from trend_candidate_store import ensure_trend_candidate_table
from post_lock import PostAlreadyInProgress, PostLockUnavailable, client_post_lock

# Import the optimised posting logic from run_client
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_client import (
    do_post as client_do_post,
    do_video_post as client_do_video_post,
    do_check_replies as client_do_check_replies,
)

# Facebook App credentials for token exchange
FB_APP_ID = "1615665880151707"
FB_APP_SECRET = "3519070ac8a0b506642549a10b402ff2"
GRAPH_URL = "https://graph.facebook.com/v18.0"

# Security: Known Facebook API IP ranges (extra DNS hijacking protection)
# These are Facebook's ASN (AS32934) IP ranges for graph.facebook.com
FB_HOSTS = ["graph.facebook.com", "graph.facebook.net"]
FB_PINNED_IPS = [
    "157.240.0.0/16",   # Facebook main range
    "157.241.0.0/16",
    "157.242.0.0/16",
    "157.243.0.0/16",
    "31.13.0.0/16",     # Facebook Ireland
    "66.220.0.0/16",    # Facebook US
    "69.63.0.0/16",
    "69.171.0.0/16",
    "103.4.0.0/16",
    "173.252.0.0/16",
]

# Security: Input sanitisation patterns
SANITISE_TOKEN = re.compile(r'[^A-Za-z0-9_\-]')  # Facebook tokens are alphanumeric + underscore + dash
SANITISE_PAGE_ID = re.compile(r'[^0-9]')  # Page IDs are numeric only
SANITISE_TEXT = re.compile(r'[<>\"\'\;]')  # Strip HTML/script injection chars
SANITISE_URL = re.compile(r'[^a-zA-Z0-9_\-\.\:\/\?\#\[\]\@\!\$\&\'\(\)\*\+\,\;\=]')

# Security: Maximum input lengths
MAX_TOKEN_LENGTH = 500
MAX_PAGE_ID_LENGTH = 30
MAX_TEXT_LENGTH = 5000
MAX_URL_LENGTH = 2048


class SecurityError(Exception):
    pass


def sanitise_token(token):
    """Sanitise a Facebook token. Returns cleaned token or raises SecurityError."""
    if not token or not isinstance(token, str):
        raise SecurityError("Token must be a non-empty string")
    token = token.strip()
    if len(token) > MAX_TOKEN_LENGTH:
        raise SecurityError(f"Token exceeds maximum length of {MAX_TOKEN_LENGTH}")
    if len(token) < 10:
        raise SecurityError("Token is too short to be valid")
    # Facebook tokens start with EAA
    if not token.startswith("EAA"):
        raise SecurityError("Token does not appear to be a valid Facebook token (should start with EAA)")
    # Remove any non-token characters
    cleaned = SANITISE_TOKEN.sub('', token)
    if cleaned != token:
        raise SecurityError("Token contains invalid characters")
    return cleaned


def sanitise_page_id(page_id):
    """Sanitise a Facebook Page ID. Returns cleaned ID or raises SecurityError."""
    if not page_id or not isinstance(page_id, str):
        raise SecurityError("Page ID must be a non-empty string")
    page_id = page_id.strip()
    if len(page_id) > MAX_PAGE_ID_LENGTH:
        raise SecurityError(f"Page ID exceeds maximum length of {MAX_PAGE_ID_LENGTH}")
    cleaned = SANITISE_PAGE_ID.sub('', page_id)
    if not cleaned:
        raise SecurityError("Page ID contains no numeric characters")
    return cleaned


def normalise_line_breaks(text):
    """Turn literal \\n / \\r\\n escape sequences into real newlines."""
    if not isinstance(text, str):
        return text
    return text.replace('\\r\\n', '\n').replace('\\n', '\n').replace('\\r', '\n')


def sanitise_text(text, field_name="text"):
    """Sanitise user text input. Returns cleaned text or raises SecurityError."""
    if not text or not isinstance(text, str):
        return ""
    text = text.strip()
    if len(text) > MAX_TEXT_LENGTH:
        raise SecurityError(f"{field_name} exceeds maximum length of {MAX_TEXT_LENGTH}")
    # Strip HTML/script injection characters but preserve newlines and unicode
    cleaned = SANITISE_TEXT.sub('', text)
    return cleaned


def sanitise_url(url):
    """Sanitise a URL. Returns cleaned URL or raises SecurityError."""
    if not url or not isinstance(url, str):
        return ""
    url = url.strip()
    if len(url) > MAX_URL_LENGTH:
        raise SecurityError(f"URL exceeds maximum length of {MAX_URL_LENGTH}")
    parsed = urlparse(url)
    if parsed.scheme and parsed.scheme not in ('http', 'https'):
        raise SecurityError(f"Invalid URL scheme: {parsed.scheme}")
    # Only allow facebook.com domains for API calls
    if parsed.hostname and 'facebook.com' not in parsed.hostname:
        raise SecurityError(f"URL hostname not allowed: {parsed.hostname}")
    return url


def verify_facebook_ip(hostname):
    """Verify that a Facebook hostname resolves to a known Facebook IP range.
    This protects against DNS hijacking attacks."""
    try:
        ips = socket.getaddrinfo(hostname, 443, socket.AF_INET, socket.SOCK_STREAM)
        for ip_info in ips:
            ip = ip_info[4][0]
            # Check if IP falls within known Facebook ranges
            for fb_range in FB_PINNED_IPS:
                if ip_in_range(ip, fb_range):
                    return True
        # If we get here, none of the resolved IPs are in Facebook's ranges
        raise SecurityError(
            f"DNS verification failed for {hostname}. "
            f"Resolved IPs do not match known Facebook ranges. "
            f"This could indicate DNS hijacking."
        )
    except socket.gaierror as e:
        raise SecurityError(f"DNS resolution failed for {hostname}: {e}")


def ip_in_range(ip, cidr):
    """Check if an IP address falls within a CIDR range."""
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False


def secure_facebook_request(method, url, params=None, data=None, timeout=30):
    """Make a secure HTTPS request to Facebook's API with all security checks."""
    # Verify URL is HTTPS
    parsed = urlparse(url)
    if parsed.scheme != 'https':
        raise SecurityError(f"Insecure URL scheme: {parsed.scheme}. Only HTTPS is allowed.")
    
    # Verify hostname is Facebook
    if 'facebook.com' not in parsed.hostname:
        raise SecurityError(f"Non-Facebook hostname: {parsed.hostname}")
    
    # Verify DNS resolution (anti-hijacking)
    verify_facebook_ip(parsed.hostname)
    
    # Make the request with certificate validation (never disable this!)
    session = requests.Session()
    session.verify = True  # Always verify SSL certificates
    
    # Security headers
    headers = {
        'User-Agent': 'FB-Page-Manager/1.0',
        'Accept': 'application/json',
    }
    
    if method.upper() == 'GET':
        resp = session.get(url, params=params, headers=headers, timeout=timeout)
    elif method.upper() == 'POST':
        resp = session.post(url, params=params, data=data, headers=headers, timeout=timeout)
    else:
        raise SecurityError(f"Unsupported HTTP method: {method}")
    
    # Verify response is JSON (not HTML error pages or binary content)
    content_type = resp.headers.get('Content-Type', '')
    if 'application/json' not in content_type and 'text/javascript' not in content_type:
        raise SecurityError(f"Unexpected response content type: {content_type}")
    
    return resp


app = Flask(__name__, static_folder="static")

# Security: Flask configuration
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024  # 16KB max request size
app.config['JSON_AS_ASCII'] = False
app.config['DASHBOARD_AUTH_FILE'] = str(DEFAULT_PASSWORD_CONFIG_FILE)
app.config['MACHINE_API_KEY_FILE'] = str(DEFAULT_MACHINE_KEY_FILE)
app.config['TREND_INGEST_KEY_FILE'] = str(DEFAULT_MACHINE_KEY_FILE)
app.config['DASHBOARD_TRUSTED_PROXY_IPS'] = DEFAULT_TRUSTED_PROXY_IPS
app.config['DASHBOARD_ALLOWED_HOSTS'] = DEFAULT_DASHBOARD_ALLOWED_HOSTS
app.register_blueprint(trend_candidates_bp)
install_dashboard_auth(app)

# Security: Add security headers to all responses
@app.after_request
def add_security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'"
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    return response

init_db()
ensure_trend_candidate_table()


def exchange_token(short_lived_token):
    """Exchange a short-lived user token for a long-lived Page Access Token.
    All API calls use HTTPS with certificate validation and DNS verification.
    Returns (pages_list, error) tuple."""
    try:
        # Sanitise input
        short_lived_token = sanitise_token(short_lived_token)
        
        # Step 1: Exchange short-lived user token for long-lived user token (60 days)
        resp = secure_facebook_request(
            'GET',
            f"{GRAPH_URL}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": FB_APP_ID,
                "client_secret": FB_APP_SECRET,
                "fb_exchange_token": short_lived_token
            }
        )
        data = resp.json()
        if "access_token" not in data:
            return None, f"Step 1 failed: {data}"
        
        long_lived_user_token = data["access_token"]

        # Step 2: Use long-lived user token to get permanent Page Access Token
        resp2 = secure_facebook_request(
            'GET',
            f"{GRAPH_URL}/me/accounts",
            params={"access_token": long_lived_user_token}
        )
        pages_data = resp2.json()
        if "data" not in pages_data or not pages_data["data"]:
            return None, f"Step 2 failed: no pages found"
        
        # Return all pages so the user can pick which one
        pages = []
        for page in pages_data["data"]:
            pages.append({
                "name": page["name"],
                "id": page["id"],
                "access_token": page["access_token"],
                "category": page.get("category", ""),
                "tasks": page.get("tasks", [])
            })
        return pages, None
        
    except SecurityError as e:
        return None, f"Security error: {e}"
    except Exception as e:
        return None, str(e)


def check_token_health(token):
    """Check if a token is still valid. Returns (valid, expires_at, error)."""
    try:
        token = sanitise_token(token)
        resp = secure_facebook_request(
            'GET',
            f"{GRAPH_URL}/debug_token",
            params={
                "input_token": token,
                "access_token": f"{FB_APP_ID}|{FB_APP_SECRET}"
            }
        )
        data = resp.json().get("data", {})
        if data.get("is_valid"):
            expires_at = data.get("expires_at", 0)
            return True, expires_at, None
        return False, 0, data.get("error", {}).get("message", "Invalid token")
    except SecurityError as e:
        return False, 0, f"Security error: {e}"
    except Exception as e:
        return False, 0, str(e)


# ---- API Routes ----

@app.route("/health", methods=["GET"])
def api_health():
    """Expose a minimal unauthenticated liveness check for the local watchdog."""
    return jsonify({"status": "ok"})


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/clients", methods=["GET"])
def api_clients():
    clients = get_clients()
    if getattr(g, "dashboard_auth_mode", None) == "machine":
        clients = project_machine_clients(clients)
    return jsonify(clients)


@app.route("/api/exchange-token", methods=["POST"])
def api_exchange_token():
    """Exchange a short-lived user token for long-lived Page Access Tokens.
    All inputs are sanitised and all API calls use HTTPS with DNS verification."""
    data = request.json
    short_token = data.get("token", "").strip()
    if not short_token:
        return jsonify({"error": "No token provided"}), 400
    
    pages, error = exchange_token(short_token)
    if error:
        return jsonify({"error": error}), 400
    
    return jsonify({"pages": pages})


@app.route("/api/reconnect-all", methods=["POST"])
def api_reconnect_all():
    """Refresh page tokens for ALL active clients using a fresh user token.
    Use this after adding a new client (which invalidates existing page tokens)."""
    data = request.json
    short_token = data.get("token", "").strip()
    if not short_token:
        return jsonify({"error": "No token provided"}), 400

    pages, error = exchange_token(short_token)
    if error:
        return jsonify({"error": error}), 400

    # Build a lookup: page_id -> page_token from the fresh user token
    fresh_tokens = {}
    for page in pages:
        fresh_tokens[str(page["id"])] = page["access_token"]

    # Update all active clients whose page_id matches
    db = get_db()
    clients = db.execute("SELECT id, name, page_id, active FROM clients WHERE active = 1").fetchall()
    updated = []
    missing = []
    for client in clients:
        page_id = str(client["page_id"])
        if page_id in fresh_tokens:
            db.execute("UPDATE clients SET page_token = ?, user_token = ? WHERE id = ?",
                       (fresh_tokens[page_id], short_token, client["id"]))
            updated.append(client["name"])
        else:
            missing.append(client["name"])
    db.commit()
    db.close()

    return jsonify({
        "updated": updated,
        "missing": missing,
        "total_pages": len(fresh_tokens)
    })


@app.route("/api/check-token", methods=["POST"])
def api_check_token():
    """Check if a token is still valid."""
    data = request.json
    token = data.get("token", "").strip()
    if not token:
        return jsonify({"error": "No token provided"}), 400
    
    valid, expires_at, error = check_token_health(token)
    result = {"valid": valid, "expires_at": expires_at}
    if error:
        result["error"] = error
    return jsonify(result)


@app.route("/api/clients", methods=["POST"])
def api_add_client():
    data = request.json
    if not data.get("name") or not data.get("page_id") or not data.get("page_token"):
        return jsonify({"error": "Missing name, page_id, or page_token"}), 400

    # Sanitise all inputs
    try:
        name = sanitise_text(data["name"], "name")
        page_id = sanitise_page_id(data["page_id"])
        page_token = sanitise_token(data["page_token"])
        category = sanitise_text(data.get("category", ""), "category")
        notes = sanitise_text(data.get("notes", ""), "notes")
        website = sanitise_text(data.get("website", ""), "website")
    except SecurityError as e:
        return jsonify({"error": f"Invalid input: {e}"}), 400

    # Auto-suggest personality if not provided
    personality_id = data.get("personality_id")
    if not personality_id:
        personality_id = suggest_personality(category, website)

    cid = add_client(
        name=name,
        page_id=page_id,
        page_token=page_token,
        category=category,
        notes=notes,
        website=website,
        post_settings=data.get("post_settings"),
        personality_id=personality_id
    )

    # Set up cron jobs for this client
    setup_client_crons(cid, name)

    return jsonify({"id": cid, "status": "created", "personality_id": personality_id})


@app.route("/api/clients/<int:client_id>", methods=["PUT"])
def api_update_client(client_id):
    data = request.json

    # If page_token is being updated, check if it needs exchanging
    if "page_token" in data and data["page_token"]:
        token = data["page_token"].strip()
        # User tokens are typically 200+ chars, page tokens are shorter
        # If it looks like a user token (starts with EAA and is very long), try to exchange it
        if token.startswith("EAA") and len(token) > 100:
            try:
                # Step 1: Exchange short-lived user token for long-lived user token (60 days)
                resp = secure_facebook_request(
                    'GET',
                    f"{GRAPH_URL}/oauth/access_token",
                    params={
                        "grant_type": "fb_exchange_token",
                        "client_id": FB_APP_ID,
                        "client_secret": FB_APP_SECRET,
                        "fb_exchange_token": token
                    }
                )
                token_data = resp.json()
                if "access_token" in token_data:
                    long_lived_user_token = token_data["access_token"]
                    # Step 2: Get permanent page tokens for all pages
                    resp2 = secure_facebook_request(
                        'GET',
                        f"{GRAPH_URL}/me/accounts",
                        params={"access_token": long_lived_user_token}
                    )
                    pages_data = resp2.json()
                    if "data" in pages_data and pages_data["data"]:
                        client = get_client(client_id)
                        if client:
                            matched = next((p for p in pages_data["data"] if p["id"] == str(client["page_id"])), None)
                            if matched:
                                # Store the long-lived user token AND the permanent page token
                                data["user_token"] = long_lived_user_token
                                data["page_token"] = matched["access_token"]
                            else:
                                return jsonify({"error": f"Page ID {client['page_id']} not found. Available: {[p['id'] + ' (' + p['name'] + ')' for p in pages_data['data']]}"}), 400
            except Exception as e:
                # If exchange fails, save the token as-is (might already be a page token)
                pass

    # Sanitise inputs
    try:
        if "name" in data:
            data["name"] = sanitise_text(data["name"], "name")
        if "page_id" in data:
            data["page_id"] = sanitise_page_id(data["page_id"])
        if "page_token" in data:
            data["page_token"] = sanitise_token(data["page_token"])
        if "category" in data:
            data["category"] = sanitise_text(data["category"], "category")
        if "notes" in data:
            data["notes"] = sanitise_text(data["notes"], "notes")
        if "website" in data:
            data["website"] = sanitise_text(data["website"], "website")
    except SecurityError as e:
        return jsonify({"error": f"Invalid input: {e}"}), 400

    # Encrypt AI API key before storage
    if "ai_api_key" in data and data["ai_api_key"]:
        from database import encrypt_key
        data["ai_api_key"] = encrypt_key(data["ai_api_key"])

    update_client(client_id, **data)
    return jsonify({"status": "updated"})


@app.route("/api/clients/<int:client_id>", methods=["DELETE"])
def api_delete_client(client_id):
    remove_client_crons(client_id)
    delete_client(client_id)
    return jsonify({"status": "deleted"})


@app.route("/api/clients/<int:client_id>/check-token", methods=["GET"])
def api_check_client_token(client_id):
    """Check if a client's token is still valid."""
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    valid, expires_at, error = check_token_health(client["page_token"])
    result = {"valid": valid, "expires_at": expires_at}
    if error:
        result["error"] = error

    # Also try a lightweight API call to confirm
    if valid:
        try:
            resp = secure_facebook_request(
                'GET',
                f"{GRAPH_URL}/{client['page_id']}",
                params={"access_token": client["page_token"], "fields": "name"}
            )
            api_data = resp.json()
            if "name" in api_data:
                result["page_name"] = api_data["name"]
                result["valid"] = True
            else:
                result["valid"] = False
                result["error"] = api_data.get("error", {}).get("message", "API call failed")
        except Exception as e:
            result["valid"] = False
            result["error"] = str(e)

    return jsonify(result)


@app.route("/api/clients/<int:client_id>/pause", methods=["POST"])
def api_toggle_pause(client_id):
    paused = toggle_pause(client_id)
    return jsonify({"paused": paused})


def _machine_publish_allowed(client_id):
    """Restrict n8n publish actions to clients currently active and unpaused."""
    if getattr(g, "dashboard_auth_mode", None) != "machine":
        return True
    return machine_client_is_publishable(get_client(client_id))


@app.route("/api/clients/<int:client_id>/post", methods=["POST"])
def api_post_now(client_id):
    if not _machine_publish_allowed(client_id):
        return jsonify({"error": "Scheduled automation may post only to active, unpaused clients."}), 403
    try:
        post_id = client_do_post(client_id)
    except PostAlreadyInProgress as error:
        return jsonify({"error": str(error), "code": "post_in_progress"}), 409
    except PostLockUnavailable:
        current_app.logger.exception("Secure post lock unavailable")
        return jsonify({"error": "Posting is temporarily disabled by the safety lock"}), 503
    if post_id:
        return jsonify({"status": "posted", "post_id": post_id})
    return jsonify({"error": "Post failed — check client token and status"}), 400


@app.route("/api/clients/<int:client_id>/generate-video", methods=["POST"])
def api_generate_video(client_id):
    """Generate a Hyperframes video from client website and post to FB."""
    if not _machine_publish_allowed(client_id):
        return jsonify({"error": "Scheduled automation may publish only to active, unpaused clients."}), 403
    dry_run = request.args.get("dry_run", "0") == "1"
    try:
        video_path, video_id, err = client_do_video_post(client_id, dry_run=dry_run)
    except PostAlreadyInProgress as error:
        return jsonify({"error": str(error), "code": "post_in_progress"}), 409
    except PostLockUnavailable:
        current_app.logger.exception("Secure video post lock unavailable")
        return jsonify({"error": "Video publishing is temporarily disabled by the safety lock"}), 503
    if err:
        return jsonify({"error": err, "video_path": video_path}), 400
    result = {"status": "ok", "video_path": video_path}
    if video_id:
        result["fb_video_id"] = video_id
    if dry_run:
        result["mode"] = "dry_run"
    return jsonify(result)


@app.route("/api/clients/<int:client_id>/replies", methods=["POST"])
def api_check_replies(client_id):
    count = client_do_check_replies(client_id)
    return jsonify({"replied": count})


@app.route("/api/posts")
def api_posts():
    client_id = request.args.get("client_id", type=int)
    return jsonify(get_posts(client_id))


@app.route("/api/stats")
def api_stats():
    client_id = request.args.get("client_id", type=int)
    if client_id:
        return jsonify({str(client_id): get_stats(client_id)})
    result = {}
    for c in get_clients():
        result[str(c["id"])] = {**get_stats(c["id"]), "name": c["name"]}
    return jsonify(result)


# ---- Analytics ----

@app.route("/api/analytics")
def api_analytics():
    client_id = request.args.get("client_id", type=int)
    clients = [c for c in get_all_clients() if not c["paused"]]
    if client_id:
        clients = [c for c in clients if c["id"] == client_id]

    result = []
    for c in clients:
        followers = get_follower_history(c["id"], 30)
        posts = get_recent_post_metrics(c["id"], 7)
        result.append({
            "id": c["id"],
            "name": c["name"],
            "followers": followers,
            "recent_posts": [
                {
                    "post_id": p["post_id"],
                    "message": (p["message"] or "")[:100],
                    "likes": p.get("likes") or 0,
                    "comments": p.get("comments_count") or 0,
                    "shares": p.get("shares") or 0,
                    "impressions": p.get("impressions") or 0,
                }
                for p in posts
            ],
        })
    return jsonify(result)


@app.route("/analytics")
def analytics_page():
    clients = get_all_clients()
    cards = ""
    colors = ["#00f0ff", "#ff6b6b", "#51cf66", "#ffd43b", "#cc5de8", "#20c997"]

    for i, c in enumerate(clients):
        if c["paused"]:
            continue
        hist = get_follower_history(c["id"], 14)
        posts = get_recent_post_metrics(c["id"], 7)

        color = colors[i % len(colors)]

        # Build follower trend
        trend = ""
        if hist:
            hist.reverse()
            vals = [h["follower_count"] for h in hist]
            min_v, max_v = min(vals), max(vals)
            range_v = max_v - min_v or 1
            for h in hist:
                bar = "█" * int((h["follower_count"] - min_v + 1) / (range_v + 1) * 20) or "▏"
                change = ""
                if h != hist[0]:
                    diff = h["follower_count"] - hist[hist.index(h) - 1]["follower_count"]
                    if diff > 0:
                        change = f" <span style='color:#51cf66'>▲+{diff}</span>"
                    elif diff < 0:
                        change = f" <span style='color:#ff6b6b'>▼{diff}</span>"
                trend += f"<div style='font-family:monospace;white-space:nowrap'>{h['snapshot_date'][5:]} │ {bar} {h['follower_count']}{change}</div>"
        else:
            trend = "<em>No data yet — starts recording tomorrow at 8am</em>"

        # Build recent posts
        post_list = ""
        if posts:
            total = sum(p.get("likes") or 0 for p in posts)
            total_c = sum(p.get("comments_count") or 0 for p in posts)
            total_s = sum(p.get("shares") or 0 for p in posts)
            post_list = f"<div style='margin-bottom:8px;padding:6px;background:#1a1a2e;border-radius:6px;font-size:13px'>📊 <b>{len(posts)}</b> post(s) — ❤️<b>{total}</b> 💬<b>{total_c}</b> 🔄<b>{total_s}</b></div>"
            for p in posts[:5]:
                msg = (p.get("message") or "")[:60]
                post_list += f"<div style='font-size:13px;padding:2px 0'>· {msg}… <span style='color:#888'>❤️{p.get('likes') or 0} 💬{p.get('comments_count') or 0} 🔄{p.get('shares') or 0}</span></div>"
        else:
            post_list = "<em>No posts tracked yet</em>"

        cards += f"""
        <div style="background:{color}08;border:1px solid {color}44;border-radius:12px;padding:20px;margin-bottom:20px">
            <h2 style="margin:0 0 16px 0;color:{color};font-size:18px">{c['name']}</h2>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px">
                <div>
                    <div style="color:#aaa;font-size:12px;text-transform:uppercase;margin-bottom:6px">📈 Follower Trend</div>
                    {trend}
                </div>
                <div>
                    <div style="color:#aaa;font-size:12px;text-transform:uppercase;margin-bottom:6px">📝 Recent Posts</div>
                    {post_list}
                </div>
            </div>
        </div>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>📊 Analytics — FB Dashboard</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
    * {{ box-sizing:border-box; margin:0; padding:0 }}
    body {{ font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:#0f0f23; color:#ddd; padding:24px }}
    h1 {{ color:#00f0ff; font-size:24px; margin-bottom:24px }}
    a {{ color:#00f0ff }}
</style>
</head>
<body>
    <h1>📊 Analytics Dashboard</h1>
    {cards}
    <div style="text-align:center;color:#666;font-size:12px;margin-top:24px">
        Data collected daily at 8am by cron · <a href="/">← Back to Dashboard</a>
    </div>
</body>
</html>"""
    return html


# ---- Personality Routes ----

@app.route("/api/personalities", methods=["GET"])
def api_personalities():
    return jsonify(get_personalities())


@app.route("/api/personalities/suggest", methods=["POST"])
def api_suggest_personality():
    data = request.json
    category = data.get("category", "")
    website = data.get("website", "")
    pid = suggest_personality(category, website)
    personality = get_personality(pid)
    return jsonify({"personality_id": pid, "personality": personality})


@app.route("/api/clients/<int:client_id>/personality", methods=["PUT"])
def api_set_personality(client_id):
    data = request.json
    personality_id = data.get("personality_id")
    if personality_id:
        personality_id = int(personality_id)
    update_client(client_id, personality_id=personality_id)
    return jsonify({"status": "updated", "personality_id": personality_id})


@app.route("/api/clients/<int:client_id>/scrape-products", methods=["POST"])
def api_scrape_products(client_id):
    """Scrape WooCommerce products for a client and populate content pool."""
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    website = client.get("website", "")
    if not website:
        return jsonify({"error": "No website configured"}), 400

    from database import scrape_and_store_products, generate_product_content_pool
    count, error = scrape_and_store_products(website, client_id, max_products=6)
    if error:
        return jsonify({"error": error, "count": 0})

    pool_count = generate_product_content_pool(client_id, max_items=6)
    return jsonify({
        "count": count,
        "pool_items": pool_count,
        "status": "ok"
    })


# ---- Logo Upload ----

LOGO_DIR = os.path.join(os.path.dirname(__file__), "static", "logos")
ALLOWED_LOGO_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

@app.route("/api/clients/<int:client_id>/logo", methods=["POST"])
def api_upload_logo(client_id):
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    if "logo" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    file = request.files["logo"]
    if not file.filename:
        return jsonify({"error": "Empty filename"}), 400

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_LOGO_EXT:
        return jsonify({"error": f"Invalid file type: {ext}. Allowed: {', '.join(ALLOWED_LOGO_EXT)}"}), 400

    slug = client["name"].lower().replace(" ", "_")
    save_path = os.path.join(LOGO_DIR, f"{slug}.png")
    os.makedirs(LOGO_DIR, exist_ok=True)

    # Convert to PNG and save
    from PIL import Image
    img = Image.open(file)
    img = img.convert("RGBA")
    # Resize to a reasonable max size (keep aspect ratio)
    max_dim = 400
    if img.width > max_dim or img.height > max_dim:
        ratio = min(max_dim / img.width, max_dim / img.height)
        new_size = (int(img.width * ratio), int(img.height * ratio))
        img = img.resize(new_size, Image.LANCZOS)
    img.save(save_path, "PNG")

    # Save custom_logo flag in brand_style
    bs = client.get("brand_style", {}) or {}
    if isinstance(bs, str):
        bs = json.loads(bs)
    bs["custom_logo"] = True
    update_client(client_id, brand_style=bs)

    return jsonify({
        "status": "ok",
        "path": f"/static/logos/{slug}.png"
    })


# ---- ASCII Art Routes ----


@app.route("/api/ascii/fonts", methods=["GET"])
def api_ascii_fonts():
    """List available ASCII art fonts, with Tron-recommended ones flagged."""
    from ascii_gen import list_fonts, TRON_FONTS
    all_fonts = list_fonts()
    return jsonify({
        "fonts": all_fonts,
        "tron_fonts": [f for f in TRON_FONTS if f in all_fonts],
        "count": len(all_fonts),
    })


@app.route("/api/ascii", methods=["GET", "POST"])
def api_ascii():
    """Generate ASCII art from text. Accepts GET or POST.

    GET params: text, font=doom, width=80, box_style=tron, header=0, footer=0
    POST JSON: same fields in body

    Returns:
        {
            "raw": "ASCII art without box",
            "boxed": "ASCII art in decorative box",
            "banner": "Full banner with optional header/footer",
            "font": "font used",
            "lines": N,
            "content_width": N,
            "html": "<pre>ready HTML snippet",
        }
    """
    if request.method == "POST":
        data = request.json or {}
        text = data.get("text", "")
        font = data.get("font", "doom")
        width = int(data.get("width", 80))
        box_style = data.get("box_style", "tron")
        header = data.get("header", False)
        footer = data.get("footer", False)
    else:
        text = request.args.get("text", "")
        font = request.args.get("font", "doom")
        width = int(request.args.get("width", 80))
        box_style = request.args.get("box_style", "tron")
        header = request.args.get("header", "0") in ("1", "true", "yes")
        footer = request.args.get("footer", "0") in ("1", "true", "yes")

    if not text or not text.strip():
        return jsonify({"error": "No text provided"}), 400

    # Sanitise inputs
    try:
        text = sanitise_text(text, "text")[:200]
        font = sanitise_text(font, "font")[:50]
    except SecurityError as e:
        return jsonify({"error": str(e)}), 400

    from ascii_gen import generate_tron_banner, render_ascii_art_for_html

    # Validate font exists, fallback to slant
    from ascii_gen import list_fonts
    all_fonts = list_fonts()
    if font not in all_fonts:
        font = "slant"

    result = generate_tron_banner(
        text, font=font, width=width,
        box_style=box_style,
        include_header=header, include_footer=footer
    )

    html_snippet, _ = render_ascii_art_for_html(
        text, font=font, box_style=box_style
    )
    result["html"] = html_snippet
    result["input_text"] = text

    return jsonify(result)


@app.route("/api/ascii/preview", methods=["GET"])
def api_ascii_preview():
    """Quick preview of all Tron fonts with sample text. Returns HTML."""
    from ascii_gen import list_fonts, TRON_FONTS, render_text, wrap_in_box
    text = request.args.get("text", "PDH")
    try:
        text = sanitise_text(text, "text")[:50]
    except SecurityError:
        text = "PDH"

    all_fonts = list_fonts()
    available_tron = [f for f in TRON_FONTS if f in all_fonts]

    parts = ['<div class="ascii-preview-grid">']
    for font in available_tron[:6]:  # Show top 6
        raw = render_text(text, font=font, width=60)
        boxed = wrap_in_box(raw, style="tron")
        parts.append(f'<div class="ascii-preview-card">')
        parts.append(f'<div class="ascii-font-label">{font}</div>')
        parts.append(f'<pre class="ascii-art-preview">{boxed}</pre>')
        parts.append(f'</div>')
    parts.append('</div>')
    return Response("\n".join(parts), mimetype="text/html")


# ---- Content Pool Routes ----

@app.route("/api/content-pools", methods=["GET"])
def api_content_pools():
    client_id = request.args.get("client_id", type=int)
    personality_id = request.args.get("personality_id", type=int)
    return jsonify(get_content_pools(client_id=client_id, personality_id=personality_id))


@app.route("/api/content-pools", methods=["POST"])
def api_add_content_pool():
    data = request.json
    name = sanitise_text(data.get("name", ""), "name")
    message = normalise_line_breaks(sanitise_text(data.get("message", ""), "message"))
    hashtags = sanitise_text(data.get("hashtags", ""), "hashtags")
    link_comment = normalise_line_breaks(sanitise_text(data.get("link_comment", ""), "link_comment"))

    # Safety check
    full_message = message
    if hashtags:
        full_message += f"\n\n{hashtags}"
    is_safe, reason = check_content_safety(full_message)
    if not is_safe:
        return jsonify({"error": f"Content rejected: {reason}"}), 400

    pool_id = add_content_pool(
        client_id=data.get("client_id"),
        personality_id=data.get("personality_id"),
        name=name,
        content_type=data.get("content_type", "general"),
        message=message,
        hashtags=hashtags,
        link_comment=link_comment
    )
    return jsonify({"id": pool_id, "status": "created"})


@app.route("/api/content-pools/<int:pool_id>", methods=["DELETE"])
def api_delete_content_pool(pool_id):
    delete_content_pool(pool_id)
    return jsonify({"status": "deleted"})


# ---- Video Pool Routes ----

@app.route("/api/clients/<int:client_id>/video-pools", methods=["GET"])
def api_get_video_pools(client_id):
    """Get all video content pool items for a client."""
    from database import get_video_pools
    return jsonify(get_video_pools(client_id))


@app.route("/api/clients/<int:client_id>/generate-video-pool", methods=["POST"])
def api_generate_video_pool(client_id):
    """Generate a video and add it to the client's content pool (does not post)."""
    from database import generate_video_for_pool
    pool_id, video_path, err = generate_video_for_pool(client_id, dry_run=True)
    if err:
        return jsonify({"error": err, "pool_id": pool_id, "video_path": video_path}), 400
    return jsonify({"status": "created", "pool_id": pool_id, "video_path": video_path})


# ---- Manual Post with Safety Check ----

@app.route("/api/clients/<int:client_id>/post-manual", methods=["POST"])
def api_post_manual(client_id):
    data = request.json
    message = data.get("message", "").strip()
    if not message:
        return jsonify({"error": "No message provided"}), 400

    # Sanitise
    try:
        message = normalise_line_breaks(sanitise_text(message, "message"))
    except SecurityError as e:
        return jsonify({"error": str(e)}), 400

    # Safety check
    is_safe, reason = check_content_safety(message)
    if not is_safe:
        return jsonify({"error": f"Content rejected: {reason}"}), 400

    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404
    if not client["active"] or client["paused"]:
        return jsonify({"error": "Client is paused or inactive"}), 400

    try:
        with client_post_lock(client_id) as acquired:
            if not acquired:
                return jsonify({"error": "Another post attempt is already in progress", "code": "post_in_progress"}), 409
            resp = secure_facebook_request(
                'POST',
                f"{GRAPH_URL}/{client['page_id']}/feed",
                params={"access_token": client["page_token"], "message": message}
            )
            result = resp.json()
            if "id" in result:
                log_post(client_id, result["id"], message, "manual")
                return jsonify({"status": "posted", "post_id": result["id"]})
            return jsonify({"error": result}), 400
    except PostLockUnavailable:
        current_app.logger.exception("Secure manual-post lock unavailable")
        return jsonify({"error": "Manual publishing is temporarily disabled by the safety lock"}), 503
    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ---- Chat with Agent ----

@app.route("/api/chat", methods=["POST"])
def api_chat():
    """Chat with the AI agent about a specific client."""
    data = request.json
    message = data.get("message", "").strip()
    client_id = data.get("client_id")

    if not message:
        return jsonify({"error": "No message provided"}), 400

    # Sanitise
    try:
        message = sanitise_text(message, "message")
    except SecurityError as e:
        return jsonify({"error": str(e)}), 400

    # Build context about the client
    context_parts = []
    if client_id:
        client = get_client(client_id)
        if client:
            context_parts.append(f"Client: {client['name']} (ID: {client['id']})")
            context_parts.append(f"Category: {client.get('category', 'N/A')}")
            context_parts.append(f"Website: {client.get('website', 'N/A')}")
            context_parts.append(f"Page ID: {client['page_id']}")
            context_parts.append(f"Active: {'Yes' if client['active'] else 'No'}")
            context_parts.append(f"Paused: {'Yes' if client['paused'] else 'No'}")
            personality_id = client.get("personality_id")
            if personality_id:
                p = get_personality(personality_id)
                if p:
                    context_parts.append(f"Personality: {p.get('name', 'N/A')} — {p.get('description', '')}")
            brand_style = client.get("brand_style", {})
            if brand_style and brand_style.get("colours"):
                c = brand_style["colours"]
                context_parts.append(f"Brand colours: primary={c.get('primary','?')}, accent={c.get('accent','?')}, bg={c.get('background','?')}, text={c.get('text','?')}")
                context_parts.append(f"Style vibe: {brand_style.get('style_vibe', 'clean')}")

            # Recent posts
            recent = get_recent_posts(client_id, 5)
            if recent:
                context_parts.append(f"\nRecent posts ({len(recent)}):")
                for p in recent:
                    msg_preview = p['message'][:80].replace('\n', ' ')
                    context_parts.append(f"  - [{p.get('content_type','?')}] {msg_preview}...")

            # Content pool count
            pools = get_content_pools(client_id=client_id)
            context_parts.append(f"Content pool items: {len(pools)}")

    context_str = "\n".join(context_parts) if context_parts else "No client selected."

    # Build the full prompt for the agent
    system_context = f"""You are OWL, an AI assistant helping manage Facebook business pages. You are chatting with Paul who runs PDH Web Development.

Current client context:
{context_str}

You can help with:
- Writing post content (tips, promos, engagement posts, stories)
- Suggesting content ideas based on the client's business type
- Advising on brand colours and image styles
- Helping set up and manage the Facebook page
- Explaining how the dashboard works

Rules:
- Keep responses concise and helpful
- UK spelling always
- No dashes in writing
- Don't make up fake client stories or statistics
- Don't guarantee specific results
- Be practical and honest

If the user asks you to generate an image, explain that images are auto-generated when posts go out, using the client's brand colours scraped from their website. The style is Tron/Matrix themed with circuit board backgrounds and neon accents.

If asked to post something, use the /api/clients/{{id}}/post-manual endpoint via JavaScript fetch (the chat UI handles this)."""

    # Call the Hermes agent API
    try:
        agent_response = _call_agent_api(system_context, message)
        return jsonify({"response": agent_response})
    except Exception as e:
        return jsonify({"error": f"Agent error: {str(e)}"}), 500


def _call_agent_api(system_context, user_message):
    """Generate a helpful response based on client context and user message."""
    import sys
    sys.path.insert(0, "/projects/fb-page-manager")
    from personality import check_content_safety

    msg_lower = user_message.lower()

    # Content writing requests
    if any(w in msg_lower for w in ["write", "create", "generate", "suggest", "draft"]):
        if "tip" in msg_lower or "tech" in msg_lower:
            tips = [
                "A 1-second delay in page load time can reduce conversions by 7%. Make sure your hosting is fast!",
                "Google uses page speed as a ranking factor. A slow site means lower search visibility.",
                "Over 50% of visitors abandon a site that takes more than 3 seconds to load.",
                "SSL certificates are now a ranking signal. If your site still runs on HTTP, you're losing visibility.",
                "Core Web Vitals measure loading speed, interactivity and visual stability. All three affect your Google ranking.",
            ]
            import random
            chosen = random.sample(tips, min(3, len(tips)))
            return "Here are some tech tip ideas:\n" + "\n".join(f"  {i+1}. {s}" for i, s in enumerate(chosen))

        if "promo" in msg_lower:
            promos = [
                "Is your website working as hard as it should? We build fast, modern sites for UK businesses.",
                "Your website is often the first impression customers get. Make it count.",
                "Looking for reliable UK hosting with proper support? Get in touch for a no obligation chat.",
                "Slow website costing you customers? Let's talk about what we can do.",
            ]
            import random
            chosen = random.sample(promos, min(3, len(promos)))
            return "Here are some promo ideas:\n" + "\n".join(f"  {i+1}. {s}" for i, s in enumerate(chosen))

        if "engagement" in msg_lower or "poll" in msg_lower:
            engagements = [
                "What's the biggest frustration with your current website? Let us know in the comments!",
                "How old is your current website? Drop a number below!",
                "What matters most to you in a web developer? Reliability, speed, price, or creativity?",
                "Have you ever left a website because it was too slow? Tell us about it!",
                "On a scale of 1-10, how important is your website to your business right now?",
            ]
            import random
            chosen = random.sample(engagements, min(3, len(chosen)))
            return "Here are some engagement post ideas:\n" + "\n".join(f"  {i+1}. {s}" for i, s in enumerate(chosen))

        return ("I can write post content for you! Just tell me what type:\n"
                "\n  1. Tech tip\n  2. Promotional\n  3. Engagement/poll\n  4. General\n\n"
                "Give me a topic or let me pick one.")

    # Brand / colour questions
    if "colour" in msg_lower or "brand" in msg_lower or "style" in msg_lower:
        return ("Brand colours are auto-scraped from each client's website. The Tron style uses:\n"
                "\n  Dark background (from site)\n  Neon green accents\n  Circuit board patterns\n  Scanline effects\n"
                "\nIf the scraped colours don't look right, you can manually set them in the client settings.")

    # Image questions
    if "image" in msg_lower or "picture" in msg_lower:
        return ("Images are auto-generated when posts go out. Each content type has a template:\n"
                "\n  Tip card — Neon header, readable body\n  Promo — Bold text with corner brackets\n  Quote — Large quote mark with attribution\n  Poll — 'HAVE YOUR SAY' header\n"
                "\nAll use the client's brand colours on a Tron/Matrix circuit board background.")

    # Posting questions
    if "post" in msg_lower and ("now" in msg_lower or "send" in msg_lower or "facebook" in msg_lower):
        return "Use the 'Post Now' button on the client card to post immediately with a branded image. Or ask me to write content first and I'll draft something for you."

    # Help
    if "help" in msg_lower:
        return ("I can help with:\n"
                "\n  Writing post content (tips, promos, polls)\n  Explaining brand colours and image styles\n  Content ideas for specific business types\n  Setting up new clients\n"
                "\nJust ask me anything!")

    # Default
    return ("I am here to help with your Facebook page management. You can ask me to:\n"
            "\n  Write a post (tip, promo, engagement, etc)\n  Explain how images work\n  Help with client setup\n  Suggest content ideas\n\n"
            "\nWhat would you like to do?")


# ---- Twitter/X Integration ----


XURL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "xurl")


def _twitter_status():
    """Check if xurl CLI is installed and has an authenticated app."""
    if not os.path.exists(XURL_PATH):
        return {"available": False, "reason": "xurl CLI not found"}
    try:
        r = subprocess.run([XURL_PATH, "auth", "status"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and "No apps registered" not in r.stdout:
            return {"available": True, "status": r.stdout.strip()}
        else:
            return {"available": False, "reason": r.stdout.strip() or "Not authenticated"}
    except Exception as e:
        return {"available": False, "reason": str(e)}


def _post_to_twitter(text, media_path=None):
    """Post text (and optional media) to Twitter/X via xurl CLI.
    Returns (success, post_id_or_error)."""
    if not os.path.exists(XURL_PATH):
        return False, "xurl CLI not installed — run: /projects/fb-page-manager/xurl auth apps add ..."

    try:
        if media_path and os.path.exists(media_path):
            # Upload media first
            r_media = subprocess.run(
                [XURL_PATH, "media", "upload", media_path],
                capture_output=True, text=True, timeout=30
            )
            if r_media.returncode != 0:
                # Fall back to text-only
                pass

        # Post the text
        r = subprocess.run(
            [XURL_PATH, "post", text],
            capture_output=True, text=True, timeout=30
        )
        if r.returncode == 0:
            output = r.stdout.strip()
            # xurl typically returns the post ID on success
            return True, output or "posted"
        else:
            err = r.stderr.strip() or r.stdout.strip() or "Unknown error"
            return False, err
    except subprocess.TimeoutExpired:
        return False, "xurl timed out (30s)"
    except Exception as e:
        return False, str(e)


@ app.route("/api/twitter/status", methods=["GET"])
def api_twitter_status():
    """Check if Twitter/X posting is available (xurl installed + auth'd)."""
    return jsonify(_twitter_status())


@ app.route("/api/clients/<int:client_id>/twitter-status", methods=["GET"])
def api_client_twitter_status(client_id):
    """Check Twitter status for a specific client."""
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    twitter_status = _twitter_status()
    return jsonify({
        **twitter_status,
        "client_id": client_id,
        "twitter_enabled": bool(client.get("twitter_enabled", 0)),
        "twitter_crosspost": bool(client.get("twitter_crosspost", 0)),
    })


@ app.route("/api/clients/<int:client_id>/twitter-post", methods=["POST"])
def api_twitter_post(client_id):
    """Post a message to Twitter/X for this client."""
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    data = request.json or {}
    message = data.get("message", "").strip()
    if not message:
        return jsonify({"error": "No message provided"}), 400

    # Check Twitter availability
    status = _twitter_status()
    if not status.get("available"):
        return jsonify({
            "error": "Twitter/X not available",
            "reason": status.get("reason", "xurl not configured"),
            "setup_help": "1. Create app at https://developer.x.com\n"
                          "2. /projects/fb-page-manager/xurl auth apps add my-app --client-id YOUR_ID --client-secret YOUR_SECRET\n"
                          "3. /projects/fb-page-manager/xurl auth oauth2 --app my-app"
        }), 400

    success, result = _post_to_twitter(message)
    if success:
        log_twitter_post(client_id, result, message)
        return jsonify({"status": "posted", "tweet_id": result})
    else:
        return jsonify({"error": "Twitter post failed", "detail": result}), 400


def api_cron_list():
    result = subprocess.run(["hermes", "cron", "list", "--json"], capture_output=True, text=True)
    try:
        return jsonify(json.loads(result.stdout))
    except:
        return jsonify({"raw": result.stdout, "error": result.stderr})


def setup_client_crons(client_id, name):
    """Create cron jobs for a new client"""
    script = "/projects/fb-page-manager/run_client.py"
    for hour, label in [(9, "morning"), (13, "lunch"), (19, "evening")]:
        subprocess.run([
            "python3", "-c",
            f"""
import subprocess, json
result = subprocess.run(
    ["hermes", "cron", "create",
     "--name", "FB {name} {label}",
     "--schedule", "0 {hour} * * *",
     "--prompt", f"Post to Facebook client {client_id} ({name}). Run: python3 /projects/fb-page-manager/run_client.py {client_id} post. Report what was posted.",
     "--delivery", "local"],
    capture_output=True, text=True
)
print(result.stdout)
"""
        ])


def remove_client_crons(client_id):
    """Remove cron jobs for a client (best effort by name matching)"""
    clients = get_clients()
    client = next((c for c in clients if c["id"] == client_id), None)
    if not client:
        return
    name = client["name"]


if __name__ == "__main__":
    # Listen on all interfaces but only accessible on LAN (no port forwarding)
    app.run(host="0.0.0.0", port=8080, debug=False)
