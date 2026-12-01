# Facebook Page Manager

A multi-client Facebook Page management dashboard running on Raspberry Pi. Auto-posts content, replies to comments (with optional AI), and provides a web dashboard for management.

## Quick Start

### Prerequisites
- Raspberry Pi (or any Linux machine)
- Python 3.13+ with venv
- Facebook Business App with Pages API
- OpenRouter API key (for AI replies)

### Installation
```bash
# Clone or copy the project
cd /projects/fb-page-manager

# Create virtual environment (if not exists)
python3 -m venv /projects/fb-page-manager/venv
source /projects/fb-page-manager/venv/bin/activate

# Install dependencies
pip install flask requests pillow cryptography bleach

# Initialise database
python3 database.py

# Start dashboard
python3 app.py
```

The dashboard runs locally at `http://localhost:8080`. Remote browser access uses the authenticated HTTPS proxy `https://fb-page-bot.haskhomelab.duckdns.org`; direct LAN HTTP access is blocked.

### Environment Setup
Create `/opt/data/.env`:
```
OPENROUTER_API_KEY=sk-or-your-key-here
FB_ENCRYPT_KEY=your-fernet-encryption-key-here
```

Generate an encryption key:
```python
from cryptography.fernet import Fernet
print(Fernet.generate_key().decode())
```

### Adding a Client
1. Go to dashboard → Add Client
2. Enter name, category, Facebook Page ID
3. Provide a short-lived user token (from Facebook Graph API Explorer)
4. Dashboard auto-exchanges to permanent page token
5. Select personality (auto-suggested)
6. Save

### Automation
n8n owns scheduled Facebook publishing; Hermes cron handles blog-to-pool refill, replies, and follower tracking. See `docs/STATE.md` for the current schedule and handover.

Manual posting

Scheduled publishing is owned by n8n. The legacy Hermes post jobs are paused.
The dashboard's “Post Now” action publishes to Facebook immediately; use it only
when an actual live post is intended. Do not use a publishing route as a test.

Manual reply check:
```bash
cd /projects/fb-page-manager && /projects/fb-page-manager/venv/bin/python3 run_client.py 1 check_replies
```

## Blog-to-Facebook Pipeline

The script `scripts/blog-to-fb.py` scans RSS articles and adds accepted drafts to the client content pool; it does not publish
them. The active Hermes refill job runs at 09:00 and 14:00 UTC. n8n owns
publishing: the regular post workflow runs at 09:00, 13:00, and 19:00 UTC, and
the separate video workflow runs Sundays at 11:00 UTC.

For PDH, the pipeline uses a 5-tier keyword match, then requires a concrete
owner-facing topic such as site monitoring/maintenance, uptime, SSL or domain
expiry, backups, accessibility, checkout, buyer personas, or product pages.
Categories, feed names, and URLs may support platform context but cannot by
themselves veto relevant article text or establish owner benefit. Eligible
articles are ranked by owner-actionable signals before the single OpenRouter
call (maximum three articles). The LLM remains the final editorial check;
WordPress release candidates and developer implementation content should not
become owner-facing posts merely because they mention WordPress.

The feed parser currently provides titles and feed metadata; summaries or
article descriptions may be absent. A valid model response with an empty
`posts` list completes review and marks that batch read; provider, HTTP, or parse
failures remain retryable. Logs distinguish these outcomes. Do not infer
per-article rejection reasons when the model response was not retained.

Manual run (not a dry run; scans/marks feed items, calls OpenRouter, and may
write the content pool):
```bash
cd /projects/fb-page-manager && ./scripts/blog-to-fb.sh
```

## Documentation

| Document | Description |
|----------|-------------|
| `docs/PROJECT_OVERVIEW.md` | System architecture, scheduled automation, database schema |
| `docs/REQUIREMENTS.md` | Feature specification, planned features, dev guidelines |
| `docs/SECURITY.md` | Security policy, input validation, API key management |
| `docs/STATE.md` | Current verified handover, open checks, next actions |

## Personality System

6 personality presets control content tone and style:

1. **Professional & Helpful** — Authoritative, educational (PDH default)
2. **Friendly & Casual** — Warm, approachable
3. **Fun & Energetic** — Emoji, polls, casual tone
4. **Bold & Direct** — Strong calls to action, no fluff
5. **Creative & Quirky** — Playful, unusual engagement
6. **Luxury & Aspirational** — Elegant, experience-focused

Content is selected using weighted random sampling based on personality AND time of day. Each personality has 10-31 templates across 5 content types (tech_tip, engagement, story, promo, myth).

## AI Replies

When enabled per client (`ai_replies_enabled = 1`):
- Comments are analysed and AI generates contextual responses
- Daily rate limit prevents runaway costs (default 5/day)
- Spam filter blocks obvious junk before API call
- Fallback chain: AI → template → safe generic
- Full conversation thread context is passed to AI
- All usage is logged to `ai_reply_log`

### Per-Client AI Provider — IMPLEMENTED

Each client can store its own AI provider, encrypted API key, model, and base URL. Keys are encrypted with Fernet using `FB_ENCRYPT_KEY`; the client-specific key takes priority over the global fallback. See `docs/REQUIREMENTS.md` section 2.1 and `docs/SECURITY.md`.

## Security

- All API calls use HTTPS with certificate validation
- Input sanitisation on all user inputs
- Content safety filter blocks prohibited content
- False advertising filter blocks fabricated claims
- Dashboard access is authenticated via the pinned HTTPS reverse proxy; the app port is not directly exposed to the internet
- API keys encrypted at rest

See `docs/SECURITY.md` for full security policy.

## Troubleshooting

### Cron script fails with "script not found"
Project scripts are under `/projects/fb-page-manager/scripts/`; the old `/opt/data/scripts/` instructions are obsolete. Check the active Hermes job with `hermes -p default cron list` and resolve the named script there.

### Blog refill reports an error or adds no posts
A successful Hermes job only means its script exited successfully. Read the captured output under `/home/pi/.hermes/cron/output/5014eb68a27c/`, distinguish a valid zero-draft review from an HTTP/provider/parse failure, then verify enabled content-pool rows. Do not rotate the Facebook token on a Page Manager `No fresh content in recent-history window` skip.

### n8n post fails or no Facebook post appears
Inspect the latest execution for workflow `ce3NL4XE9uTtopt6`, then check the Page Manager `post_attempts` row for its reason and compare eligible pool items with recent-post history. A generic HTTP 400 can represent a deliberate content skip, not a Facebook-token error. See `docs/STATE.md` for the current handover.

### OpenRouter rate limit
OpenRouter is used by the blog-refill and optional AI-reply paths; n8n's Facebook publish request itself does not use OpenRouter. Inspect the refill log/API error and retry according to the next schedule rather than changing the publisher.

### Dashboard not loading
1. Check Flask is running: `curl -s http://localhost:8080/`
2. Check the watchdog: `bash /projects/fb-page-manager/scripts/fb-watchdog.sh`
3. Restart manually: `bash /projects/fb-page-manager/scripts/restart.sh`

### Posts show literal `\n` instead of line breaks
A Python template with `\\n` (double backslash) becomes literal backslash+n —
Facebook prints it as text. Fixed 2026-11-19: the offending `personality.py`
story template was corrected, `run_client.py` `cleanup_post_text()` now
normalises escapes for all automated posts, and `app.py`
`normalise_line_breaks()` cleans `/post-manual` and `/content-pools` payloads
at ingest. Restart the dashboard after editing `app.py`:
`bash scripts/restart.sh`. Diagnostic:
`SELECT count(*) FROM posts WHERE message LIKE '%'||char(92)||'n%';` (want 0).

### Duplicate personality content
Automated posting excludes the last 90 posts from candidate selection. If every custom-pool and personality-template candidate is within that recent-history window, Page Manager skips rather than repeats; inspect `post_attempts.reason` and replenish fresh content.

## Facebook App Setup

1. Create Business App at developers.facebook.com
2. Add Pages API product
3. Get App ID and App Secret
4. Publish app to Live mode
5. Exchange user token → long-lived token → permanent page token
6. Store page token in dashboard

Required permissions:
- `pages_manage_posts`
- `pages_read_engagement`
- `pages_manage_engagement`
