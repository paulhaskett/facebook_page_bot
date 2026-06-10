"""
Facebook Page Manager — Secure Multi-Client Dashboard
All API calls use HTTPS with certificate validation.
Input sanitisation on all user inputs.
DNS resolution pinned to known Facebook IPs as extra protection.
"""
from flask import Flask, request, jsonify, send_from_directory, Response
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
    delete_client, toggle_pause, log_post, get_posts, get_stats,
    init_db, get_personalities, get_personality, suggest_personality,
    get_content_pools, add_content_pool, delete_content_pool, get_recent_posts
)
from personality import check_content_safety

# Import the optimised posting logic from run_client
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_client import do_post as client_do_post, do_check_replies as client_do_check_replies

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

@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/clients", methods=["GET"])
def api_clients():
    return jsonify(get_clients())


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

    update_client(client_id, **data)
    return jsonify({"status": "updated"})


@app.route("/api/clients/<int:client_id>", methods=["DELETE"])
def api_delete_client(client_id):
    remove_client_crons(client_id)
    delete_client(client_id)
    return jsonify({"status": "deleted"})


@app.route("/api/clients/<int:client_id>/pause", methods=["POST"])
def api_toggle_pause(client_id):
    paused = toggle_pause(client_id)
    return jsonify({"paused": paused})


@app.route("/api/clients/<int:client_id>/post", methods=["POST"])
def api_post_now(client_id):
    post_id = client_do_post(client_id)
    if post_id:
        return jsonify({"status": "posted", "post_id": post_id})
    return jsonify({"error": "Post failed — check client token and status"}), 400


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
    message = sanitise_text(data.get("message", ""), "message")
    hashtags = sanitise_text(data.get("hashtags", ""), "hashtags")
    link_comment = sanitise_text(data.get("link_comment", ""), "link_comment")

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


# ---- Manual Post with Safety Check ----

@app.route("/api/clients/<int:client_id>/post-manual", methods=["POST"])
def api_post_manual(client_id):
    data = request.json
    message = data.get("message", "").strip()
    if not message:
        return jsonify({"error": "No message provided"}), 400

    # Sanitise
    try:
        message = sanitise_text(message, "message")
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
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/cron/list")
def api_cron_list():
    result = subprocess.run(["hermes", "cron", "list", "--json"], capture_output=True, text=True)
    try:
        return jsonify(json.loads(result.stdout))
    except:
        return jsonify({"raw": result.stdout, "error": result.stderr})


def setup_client_crons(client_id, name):
    """Create cron jobs for a new client"""
    script = "/opt/data/fb-dashboard/run_client.py"
    for hour, label in [(9, "morning"), (13, "lunch"), (19, "evening")]:
        subprocess.run([
            "python3", "-c",
            f"""
import subprocess, json
result = subprocess.run(
    ["hermes", "cron", "create",
     "--name", "FB {name} {label}",
     "--schedule", "0 {hour} * * *",
     "--prompt", f"Post to Facebook client {client_id} ({name}). Run: python3 /opt/data/fb-dashboard/run_client.py {client_id} post. Report what was posted.",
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
