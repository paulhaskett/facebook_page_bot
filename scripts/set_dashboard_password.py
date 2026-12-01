#!/usr/bin/env python3
"""Set or reset the FB Page Manager dashboard Basic Auth password.

Run this script locally on the Pi terminal. It reads the password with getpass,
stores only a salted Werkzeug hash in a 0600 file, and never prints the password.
The browser dashboard is restricted to loopback; use VS Code/SSH port forwarding.
"""

import getpass
import sys
from pathlib import Path

# Direct script execution puts scripts/ on sys.path, not the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard_auth import DEFAULT_PASSWORD_CONFIG_FILE, save_dashboard_credentials


def main():
    """Prompt locally and write a private authentication config file."""
    username = input("Dashboard username [admin]: ").strip() or "admin"
    password = getpass.getpass("Dashboard password (minimum 16 characters): ")
    confirmation = getpass.getpass("Confirm dashboard password: ")
    if password != confirmation:
        print("Passwords did not match; no credentials were changed.", file=sys.stderr)
        return 1
    try:
        path = save_dashboard_credentials(username, password)
    except ValueError as error:
        print(f"Credentials were not saved: {error}", file=sys.stderr)
        return 1
    print(f"Dashboard credentials saved for {username!r} in {path} (password stored as a hash).")
    print("Use a VS Code/SSH port forward to access the dashboard; do not use the Pi LAN URL for password entry.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
