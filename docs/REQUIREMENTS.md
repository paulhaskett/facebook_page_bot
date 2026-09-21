# Requirements & Feature Specification

## Document Purpose
This document describes the full feature set and requirements for the Facebook Page Manager, including implemented features and planned improvements. Written for a junior developer to understand the system and continue development.

---

## 1. Core Features (Implemented)

### 1.1 Multi-Client Management
- Add/remove clients via dashboard
- Each client has: name, category, Facebook Page ID, access token, personality
- Pause/resume per client (for non-payment)
- Per-client brand style (colours, fonts, logo)

### 1.2 Automated Posting
- 3 posts per day per client (configurable hours: default 9am, 1pm, 7pm UTC)
- Content selected from personality-weighted templates
- Branded image generated per post (Tron/Matrix style)
- **ASCII art posting:** `--ascii` flag renders pyfiglet text as a CRT terminal-style image
- Links posted as first comment (not in post body — Facebook penalises link posts)
- Posts logged to database with type tracking

### 1.3 Personality System
- 6 personality presets:
  1. Professional & Helpful (PDH default)
  2. Friendly & Casual
  3. Fun & Energetic
  4. Bold & Direct
  5. Creative & Quirky
  6. Luxury & Aspirational
- Weighted content selection by personality AND time of day
- Per-client personality overrides via content_pools table
- Auto-suggestion of personality based on business category

### 1.4 Comment Replies
- Check for new comments every 2 hours
- Hierarchical thread traversal — replies to latest human comment
- Template-based replies matched to personality tone
- AI-powered replies (optional, per-client)
- "[auto reply]" disclosure on generic/question replies

### 1.5 AI Reply System
- Optional per-client toggle (`ai_replies_enabled`)
- Daily rate limit per client (`ai_daily_limit`, default 5)
- Spam filter before API call
- Fallback chain: AI reply → template reply → safe generic reply
- Full conversation context passed to AI
- Usage logged to `ai_reply_log` table

### 1.6 Dashboard
- Dark-themed web UI at http://192.168.0.77:8080
- Client list with status, personality, post count
- Add/edit/delete clients
- Manual post button
- Content pool management per client
- Token health check button
- Floating chat panel for AI assistance
- Auto-refresh every 30 seconds

### 1.7 Security
- Content safety filter (Facebook Community Standards)
- False advertising filter (no fabricated claims, fake stats, guarantees, urgency)
- HTTPS for all API calls
- Input sanitisation on all user inputs
- No secrets in source code

---

## 2. Planned / Missing Features

### 2.1 Per-Client AI Provider Settings — IMPLEMENTED ✅

Each client can now have their own AI provider configuration:

**Database columns added:**
- `ai_provider` — provider name (openrouter, anthropic, openai, custom)
- `ai_api_key` — encrypted API key (Fernet encryption)
- `ai_model` — model identifier
- `ai_base_url` — custom API endpoint

**Priority:** client key → global OPENROUTER_KEY fallback → template reply

**Encryption:** AES-256 via Fernet. Key from `FB_ENCRYPT_KEY` env var.

**Dashboard:** Provider dropdown, model input, masked API key input, base URL input.

### 2.2 Multi-Client Cron Jobs — IMPLEMENTED ✅

Single cron job per time slot iterates all active, non-paused clients:
- `fb-post-all.sh` — runs at 9am/1pm/7pm UTC for all clients
- `fb-replies-all.sh` — runs every 2 hours for all clients
- 2-second delay between clients to avoid rate limits

### 2.3 Per-Client Posting Schedule
**Current:** All clients post at 9am/1pm/7pm UTC.

**Planned:** Each client configurable via `post_settings` JSON column (already exists in DB but not fully used).

### 2.4 GitHub Backup
**Current:** Repo created at https://github.com/paulhaskett/facebook_page_bot but code not pushed (token issues).

**Planned:** Push code with PAT or use SSH key (ssh-ed25519 key already generated).

### 2.5 Facebook Ads Manager API
Future feature when budget allows.

---

## 3. Security Requirements — READ THIS FIRST

### 3.1 Security-First Approach
All development must follow security-first principles. Security is baked in from line 1, never bolted on.

### 3.2 Input Validation
- All user inputs must be sanitised before database insertion
- Use Flask's built-in escaping for HTML output
- Validate URLs (must be HTTPS)
- Validate API keys (format check, test call)

### 3.3 API Key Storage
- NEVER store API keys in source code
- NEVER commit keys to git
- Encrypt keys at rest in database
- Mask keys in UI (show only last 4 chars)
- Use environment variables for global keys

### 3.4 Database Security
- Use parameterized queries only (no string concatenation)
- Limit database permissions
- Regular backups

### 3.5 Content Safety
- All content must pass safety filter before posting
- No hate speech, violence, sexual content, scams
- No false advertising (fabricated stories, fake stats)
- No absolute guarantees
- No fake urgency

### 3.6 Network Security
- Dashboard accessible on LAN only (no port forwarding)
- All Facebook API calls over HTTPS
- Certificate validation enabled

### 3.7 Rate Limiting
- AI replies have per-client daily limits
- Facebook API calls respect rate limits
- Cron jobs use no_agent mode to avoid OpenRouter rate limits

---

## 4. Development Guidelines

### 4.1 File Structure
```
fb-dashboard/
├── app.py              # Flask dashboard — API + frontend
├── run_client.py       # Cron job execution — posting + replies
├── personality.py      # Content templates + safety filters
├── database.py         # SQLite schema + queries
├── image_gen.py        # Branded image generation
├── ascii_gen.py        # ASCII art banners + terminal-style image renderer
├── static/
│   └── index.html      # Dashboard frontend (single file, includes ASCII art panel)
├── docs/               # Documentation
│   ├── PROJECT_OVERVIEW.md
│   └── REQUIREMENTS.md  # This file
└── dashboard.db        # SQLite database (gitignored)
```

### 4.2 Adding a New Client
1. Open dashboard → Add Client
2. Enter name, category, Facebook Page ID, user token
3. Dashboard auto-exchanges to permanent page token
4. Select personality (auto-suggested based on category)
5. Scape brand style from website (optional)
6. Save — cron jobs will start posting

### 4.3 Adding Content Templates
1. Open dashboard → Client → Content Pools
2. Add new content with type (tech_tip, engagement, story, promo, myth)
3. Content is used for that specific client only
4. Falls back to personality templates if no custom content

### 4.4 Testing
- Manual post: Click "Post Now" on client in dashboard
- Manual reply check: Click "Check Replies"
- Token health: Click "Check Token"
- Cron scripts can be run manually: `/opt/data/scripts/fb-post.sh`

### 4.5 Cron Job Maintenance
- View jobs: `cron tool action=list`
- Update job: `cron tool action=update job_id=<id>`
- Scripts must be in `/opt/data/scripts/`
- Scripts use `no_agent: true` (no LLM, just run and report stdout)

---

## 5. Environment

- **Platform:** Raspberry Pi 4 (Linux 6.12.75+rpt-rpi-2712)
- **IP:** 192.168.0.77
- **Python:** 3.13.5 in venv at `/projects/fb-page-manager/venv/`
- **Database:** SQLite at `/projects/fb-page-manager/dashboard.db`
- **Facebook API:** v18.0
- **AI Provider:** OpenRouter (openrouter/owl-alpha)
- **HERMES_HOME:** /opt/data
