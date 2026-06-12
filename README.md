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
cd /opt/data/fb-dashboard

# Create virtual environment (if not exists)
python3 -m venv /opt/data/fb-dashboard-env
source /opt/data/fb-dashboard-env/bin/activate

# Install dependencies
pip install flask requests pillow cryptography bleach

# Initialise database
python3 database.py

# Start dashboard
python3 app.py
```

The dashboard will be available at `http://192.168.0.77:8080`.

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

### Cron Jobs
The system uses 6 cron jobs for automation. See `docs/PROJECT_OVERVIEW.md` for details.

Manual post test:
```bash
/opt/data/scripts/fb-post.sh
```

Manual reply check:
```bash
cd /opt/data/fb-dashboard && /opt/data/fb-dashboard-env/bin/python3 run_client.py 1 check_replies
```

## Documentation

| Document | Description |
|----------|-------------|
| `docs/PROJECT_OVERVIEW.md` | System architecture, file structure, cron jobs, database schema |
| `docs/REQUIREMENTS.md` | Feature specification, planned features, dev guidelines |
| `docs/SECURITY.md` | Security policy, input validation, API key management |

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

### ⚠️ Per-Client AI Provider — NOT YET IMPLEMENTED

Currently all AI replies use the global OpenRouter key. The system needs per-client provider settings:
- `ai_provider` — which AI service (openrouter, anthropic, custom)
- `ai_api_key` — client's own key (encrypted at rest)
- `ai_model` — model identifier
- `ai_base_url` — custom API endpoint

See `docs/REQUIREMENTS.md` section 2.1 for full specification.

## Security

- All API calls use HTTPS with certificate validation
- Input sanitisation on all user inputs
- Content safety filter blocks prohibited content
- False advertising filter blocks fabricated claims
- Dashboard accessible on LAN only
- API keys encrypted at rest

See `docs/SECURITY.md` for full security policy.

## Troubleshooting

### Cron job fails with "script not found"
Scripts must be in `/opt/data/scripts/` with `.sh` extension and `750` permissions.

### Cron job fails with "HTTP 429"
OpenRouter rate limit hit. Posting jobs use `no_agent: true` to avoid this. AI replies have daily limits.

### No posts appearing
1. Check Facebook Page token is valid (dashboard → Check Token)
2. Check cron job last status
3. Manually run: `/opt/data/scripts/fb-post.sh`
4. Check `dashboard.db` → posts table

### Dashboard not loading
1. Check Flask is running: `curl -s http://localhost:8080/`
2. Check watchdog: `/opt/data/scripts/fb-watchdog.sh`
3. Restart manually: `cd /opt/data/fb-dashboard && /opt/data/fb-dashboard-env/bin/python3 app.py`

### Duplicate personality content
The weighted random selector avoids repeats for the last 15 posts. With 31 templates for personality 1, you get about 10 unique days before any repeat.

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
