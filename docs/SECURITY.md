# Security Policy & Guidelines

## Purpose
This document defines the security standards for the Facebook Page Manager. All developers MUST read and follow these guidelines.

---

## 1. Security Principles

1. **Security by design** — Never bolt on security after the fact
2. **Least privilege** — Only grant the minimum permissions needed
3. **Defense in depth** — Multiple layers of protection
4. **Fail safe** — If something fails, default to the secure option
5. **Never trust user input** — Validate and sanitise everything

---

## 2. API Key Management

### Rules
- API keys MUST NEVER appear in source code
- API keys MUST NEVER be committed to git
- API keys stored in the database MUST be encrypted
- Global keys go in `/opt/data/.env` (not in the project directory)
- Per-client keys go in the `clients` table, encrypted

### Encryption at Rest
```python
# Use Fernet symmetric encryption
# Key stored in environment variable: FB_ENCRYPT_KEY
from cryptography.fernet import Fernet

def encrypt_key(key: str) -> str:
    f = Fernet(os.environ['FB_ENCRYPT_KEY'])
    return f.encrypt(key.encode()).decode()

def decrypt_key(encrypted: str) -> str:
    f = Fernet(os.environ['FB_ENCRYPT_KEY'])
    return f.decrypt(encrypted.encode()).decode()
```

### Masking in UI
Always mask API keys in the dashboard:
```
Display: sk-...xyz
Actual:  sk-abc123def456xyz
```

---

## 3. Input Validation

### All User Inputs
```python
import re
import bleach

def sanitise_input(text: str) -> str:
    """Remove potentially dangerous content."""
    text = text.strip()
    text = bleach.clean(text, tags=[], attributes={}, strip=True)
    return text[:10000]  # length limit

def validate_facebook_id(page_id: str) -> bool:
    """Facebook IDs are numeric strings."""
    return bool(re.match(r'^[0-9]+$', page_id))

def validate_url(url: str) -> bool:
    """URLs must be HTTPS."""
    return url.startswith('https://')

def validate_api_key(key: str) -> bool:
    """Basic format check for API keys."""
    return len(key) >= 16 and not any(c in key for c in [' ', '\n', '\t'])
```

### Facebook-Specific
- Page IDs must be numeric
- Tokens must not contain spaces
- Graph API version must be pinned (currently v18.0)

---

## 4. Content Safety

### Global Filters (apply to ALL clients and ALL personalities)

**ALL content filters are global.** They apply to every client, every personality, every content type, and every content pool. No client can bypass safety filters by changing personality or content settings.

Located in `personality.py` → `check_content_safety()`

**Blocked content (global):**
- Hate speech / discrimination
- Sexual content
- Violence / threats
- Scams / misleading claims
- Drugs
- Dangerous misinformation
- Excessive caps (>70%)
- Excessive emoji (>5 per line)
- Word repetition (<40% unique)

**False advertising filter (global):**
- **ALL fabricated client anecdotes** — the system must never invent fictional client stories, testimonials, or case studies. This includes:
  - "A client came to us..." / "We had a client..." / "One of our clients..."
  - "They were struggling... we sorted them out..."
  - "After we... they saw / they got / they noticed..."
  - "Within X months... they had..."
  - "Last month / last week we took on..."
  - "They'd been running / paying / struggling..."
  - "They rang us / messaged us saying..."
  - "Their site went from X to Y..."
  - "We once took on / worked with..."
- Fake statistics ("studies show 95% of businesses fail")
- Absolute guarantees ("guaranteed to double your money")
- Fake urgency ("only 3 spots left today")

**Enforcement in `run_client.py`:**
- Every piece of content is checked against `check_content_safety()` before posting
- If content fails, the system tries up to 5 alternative picks
- If all 5 attempts fail, the post is skipped entirely
- There is NO fallback to unfiltered content — blocked content never gets posted

**Content pool rules:**
- Pre-loaded personality templates are audited to pass all global filters
- Client-specific content pools (added via dashboard) are also checked before posting
- The "story" content type must NOT contain fabricated client anecdotes — stories should be general observations, industry insights, or clearly hypothetical scenarios

---

## 5. Database Security

### Parameterized Queries Only
```python
# CORRECT
c.execute("SELECT * FROM clients WHERE id = ?", (client_id,))

# WRONG — SQL injection vulnerability
c.execute(f"SELECT * FROM clients WHERE id = {client_id}")
```

### Sensitive Columns
These columns contain sensitive data and must never be logged:
- `page_token`
- `user_token`
- `ai_api_key` (encrypted at rest with Fernet; key from `FB_ENCRYPT_KEY`)

---

## 6. Network Security

### Dashboard
- Dashboard Basic Auth is active for loopback/SSH tunnels and the pinned HTTPS reverse proxy at `192.168.0.9` for host `fb-page-bot.haskhomelab.duckdns.org`; forwarded HTTPS and exact host are required.
- All browser mutations require same-origin `Origin` and `X-Requested-With`; trend review POSTs only change editorial state, are excluded from the n8n machine-key allowlist, and never publish.
- `/health` is the only unauthenticated status route and returns no private data.
- TLS terminates at the Nginx proxy; the proxy-to-app hop is HTTP on the trusted LAN. Use upstream TLS too if that LAN hop must be encrypted.
- The password hash is configured with private permissions. Machine `/api/clients` returns only id/name/active/paused; scheduled post/video routes require an active, unpaused client.
- Scheduled, manual, and direct video publishing paths use an owner-private per-client OS lock; contention returns a conflict/skip, and unsafe lock storage fails closed before Facebook requests. This prevents overlapping local attempts, not ambiguous network delivery: if Graph API may have accepted a post but the response was lost, reconcile the Page before retrying.

### Facebook API
- All calls use HTTPS
- Certificate validation enabled
- API version pinned (v18.0)
- Rate limit handling with exponential backoff

---

## 7. Cron Job Security

- Scripts run as `hermes` user (not root)
- Scripts must be owned by `hermes:hermes` with `750` permissions
- No secrets passed as command-line arguments (use environment or files)
- Script output should not contain sensitive data

---

## 8. Error Handling

- Never expose stack traces to users
- Log errors server-side only
- Return generic error messages to client
- Don't leak database structure in errors

```python
# CORRECT
try:
    result = post_to_facebook(data)
except Exception as e:
    app.logger.error(f"Post failed for client {client_id}: {e}")
    return jsonify({"error": "Posting failed. Please try again."}), 500

# WRONG
except Exception as e:
    return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500
```

---

## 9. Secret Management

| Secret | Storage Location | Notes |
|--------|-----------------|-------|
| Facebook App Secret | `/opt/data/.env` | Never in code |
| OpenRouter API Key | `/opt/data/.env` | Global fallback |
| Client AI API Keys | `clients` table (encrypted) | Per-client, encrypted |
| Facebook Page Tokens | `clients` table | Database, not env |
| Trend digest ingestion key | `/home/pi/.hermes/fb-page-manager-trend-ingest.key` (0600) and encrypted n8n credential | Machine access: `/api/clients` returns only id/name/active/paused; scheduled post/video routes require active and unpaused client; trend-ingest route. Never place in workflow code or logs |
| Dashboard Basic Auth | `/home/pi/.hermes/fb-page-manager-dashboard-auth.json` (0600; configured) | Contains username and password hash only; password entered locally via `scripts/set_dashboard_password.py` |

### .env File Structure
```
OPENROUTER_API_KEY=sk-or-v1-...
FB_ENCRYPT_KEY=...
```

### .gitignore
```
dashboard.db
.env
*.pyc
__pycache__/
static/generated_images/
```

---

## 10. Code Review Checklist

Before any commit, verify:
- [ ] No hardcoded secrets or API keys
- [ ] All database queries use parameterized statements
- [ ] User inputs are validated and sanitised
- [ ] Error messages don't leak sensitive data
- [ ] New content passes safety filters
- [ ] API calls use HTTPS
- [ ] No debug prints or logging of sensitive data
- [ ] Cron scripts have correct permissions
