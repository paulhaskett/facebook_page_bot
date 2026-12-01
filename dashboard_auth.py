"""LAN dashboard authentication and CSRF checks for the FB Page Manager.

Browser access may use either loopback (for an SSH/VS Code tunnel) or the explicitly
trusted HTTPS reverse proxy. Never trust forwarded headers from arbitrary clients.
Browser mutations additionally require a same-origin Origin and X-Requested-With
headers. n8n uses the existing private service key only on allowlisted routes.

Fail-closed invariants: a missing/mis-permissioned credential file blocks
browser access; machine credentials are accepted only on allowlisted paths; no
browser mutation works without CSRF checks; /health returns no private data.
"""

import hmac
import ipaddress
import json
import os
import re
import stat
from pathlib import Path

from flask import Response, current_app, g, request
from werkzeug.security import check_password_hash, generate_password_hash

DEFAULT_PASSWORD_CONFIG_FILE = Path.home() / ".hermes" / "fb-page-manager-dashboard-auth.json"
DEFAULT_MACHINE_KEY_FILE = Path.home() / ".hermes" / "fb-page-manager-trend-ingest.key"
MACHINE_KEY_HEADER = "X-Trend-Ingest-Key"
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
MACHINE_CLIENT_FIELDS = ("id", "name", "active", "paused")
MACHINE_POST_PATH = re.compile(r"^/api/clients/[0-9]+/(post|generate-video)$")
DEFAULT_TRUSTED_PROXY_IPS = frozenset({"192.168.0.9"})
DEFAULT_DASHBOARD_ALLOWED_HOSTS = frozenset({"fb-page-bot.haskhomelab.duckdns.org"})


def project_machine_clients(clients):
    """Return only scheduling metadata; never expose page or user tokens to n8n."""
    return [
        {field: client.get(field) for field in MACHINE_CLIENT_FIELDS}
        for client in clients
        if isinstance(client, dict)
    ]


def machine_client_is_publishable(client):
    """Match n8n's active/unpaused filter at the server-side posting boundary."""
    return bool(client and client.get("active") is True and client.get("paused") is False)


def read_private_file(path):
    """Read an app-owned regular file with no group/world permissions."""
    file_path = Path(path)
    try:
        info = file_path.lstat()
        mode = stat.S_IMODE(info.st_mode)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or mode & 0o077:
            return ""
        return file_path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_dashboard_credentials(path=None):
    """Load the local username/password hash; return None if unavailable/invalid."""
    raw = read_private_file(path or DEFAULT_PASSWORD_CONFIG_FILE)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    username = data.get("username") if isinstance(data, dict) else None
    password_hash = data.get("password_hash") if isinstance(data, dict) else None
    if not isinstance(username, str) or not username or len(username) > 64:
        return None
    if not isinstance(password_hash, str) or len(password_hash) < 32:
        return None
    return {"username": username, "password_hash": password_hash}


def save_dashboard_credentials(username, password, path=None):
    """Atomically store a Werkzeug password hash in a private configuration file."""
    username = str(username or "").strip()
    if not username or len(username) > 64:
        raise ValueError("Username must be 1–64 characters")
    if not isinstance(password, str) or len(password) < 16:
        raise ValueError("Password must be at least 16 characters")

    target = Path(path or DEFAULT_PASSWORD_CONFIG_FILE)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    payload = json.dumps(
        {"username": username, "password_hash": generate_password_hash(password)},
        separators=(",", ":"),
    )
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target


def _normalise_ip(value):
    """Return a canonical IP string, including mapped IPv4 addresses."""
    try:
        address = ipaddress.ip_address(value or "")
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        return str(address)
    except ValueError:
        return ""


def _is_loopback_address(remote_addr):
    """Allow direct browser auth only on loopback/SSH-forwarded connections."""
    address = _normalise_ip(remote_addr)
    return bool(address and ipaddress.ip_address(address).is_loopback)


def _normalise_host(value):
    """Canonicalise a proxy host and strip only the default HTTPS port."""
    host = (value or "").split(",", 1)[0].strip().lower()
    if host.endswith(":443"):
        host = host[:-4]
    return host.rstrip(".")


def _external_browser_origin(remote_addr, headers, request_scheme, request_host,
                             trusted_proxy_ips, allowed_hosts):
    """Resolve the browser origin only from loopback or a named HTTPS proxy."""
    if _is_loopback_address(remote_addr):
        return f"{request_scheme}://{request_host}"

    peer_ip = _normalise_ip(remote_addr)
    trusted_ips = {_normalise_ip(value) for value in trusted_proxy_ips}
    if not peer_ip or peer_ip not in trusted_ips:
        return None
    if headers.get("X-Forwarded-Proto", "").strip().lower() != "https":
        return None

    forwarded_host = headers.get("X-Forwarded-Host") or request_host
    external_host = _normalise_host(forwarded_host)
    permitted_hosts = {_normalise_host(value) for value in allowed_hosts}
    if not external_host or external_host not in permitted_hosts:
        return None
    return f"https://{external_host}"


def _machine_path_is_allowed(method, path):
    """Limit the n8n service credential to known automation endpoints."""
    if method == "GET" and path == "/api/clients":
        return True
    if method == "POST" and (path == "/api/trend-candidates/ingest" or MACHINE_POST_PATH.fullmatch(path)):
        return True
    return False


def _is_machine_request(path, method, headers, key_file=None):
    """Authenticate n8n only when its secret is used on an allowlisted route."""
    if not _machine_path_is_allowed(method, path):
        return False
    expected = read_private_file(key_file or DEFAULT_MACHINE_KEY_FILE)
    supplied = headers.get(MACHINE_KEY_HEADER, "")
    return bool(expected and len(expected) >= 32 and supplied and hmac.compare_digest(supplied, expected))


def _verify_browser_credentials(authorization, credential_config):
    """Verify a Basic Auth header against the locally stored salted password hash."""
    if not authorization or authorization.type.lower() != "basic":
        return False
    if authorization.username != credential_config["username"]:
        return False
    try:
        return check_password_hash(credential_config["password_hash"], authorization.password or "")
    except (TypeError, ValueError):
        return False


def install_dashboard_auth(app):
    """Install global Basic Auth, machine API auth, and browser CSRF enforcement."""

    @app.before_request
    def require_dashboard_auth():
        if request.path == "/health" and request.method in {"GET", "HEAD"}:
            return None

        machine_key_file = app.config.get("MACHINE_API_KEY_FILE", DEFAULT_MACHINE_KEY_FILE)
        if _is_machine_request(
            request.path, request.method, request.headers, key_file=machine_key_file
        ):
            g.dashboard_auth_mode = "machine"
            return None

        credential_path = app.config.get("DASHBOARD_AUTH_FILE", DEFAULT_PASSWORD_CONFIG_FILE)
        credentials = load_dashboard_credentials(credential_path)
        if credentials is None:
            return Response(
                "Dashboard password is not configured. Run scripts/set_dashboard_password.py locally.",
                status=503,
                mimetype="text/plain",
            )

        # Passwords are accepted only over loopback tunnels or the pinned HTTPS proxy.
        expected_origin = _external_browser_origin(
            request.remote_addr,
            request.headers,
            request.scheme,
            request.host,
            app.config.get("DASHBOARD_TRUSTED_PROXY_IPS", DEFAULT_TRUSTED_PROXY_IPS),
            app.config.get("DASHBOARD_ALLOWED_HOSTS", DEFAULT_DASHBOARD_ALLOWED_HOSTS),
        )
        if expected_origin is None:
            return Response(
                "Use the configured HTTPS dashboard domain or a loopback SSH/VS Code tunnel.",
                status=403,
                mimetype="text/plain",
            )
        if not _verify_browser_credentials(request.authorization, credentials):
            return Response(
                "Authentication required.",
                status=401,
                headers={"WWW-Authenticate": 'Basic realm="FB Page Manager"'},
                mimetype="text/plain",
            )

        g.dashboard_auth_mode = "browser"
        g.dashboard_user = request.authorization.username
        if request.method in MUTATING_METHODS:
            if request.headers.get("Origin") != expected_origin:
                return Response("Cross-origin request rejected.", status=403, mimetype="text/plain")
            if request.headers.get("X-Requested-With") != "XMLHttpRequest":
                return Response("CSRF verification failed.", status=403, mimetype="text/plain")
        return None

    return require_dashboard_auth
