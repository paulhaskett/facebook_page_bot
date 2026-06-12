# Facebook Page Manager — Project Overview

## What This Is

A multi-client Facebook Page management dashboard running on a Raspberry Pi (192.168.0.77). It auto-posts content to client Facebook Pages, replies to comments, and provides a web dashboard for management.

## Architecture

```
Raspberry Pi (192.168.0.77)
├── Flask Dashboard (port 8080) — /opt/data/fb-dashboard/app.py
├── Cron Jobs (6 total) — posting, replies, watchdog
├── SQLite Database — /opt/data/fb-dashboard/dashboard.db
├── Personality Engine — /opt/data/fb-dashboard/personality.py
├── Posting Script — /opt/data/fb-dashboard/run_client.py
├── Image Generator — /opt/data/fb-dashboard/image_generator.py
└── Scripts — /opt/data/scripts/fb-post.sh, fb-watchdog.sh
```

## Key Files

| File | Purpose |
|------|---------|
| `app.py` | Flask web dashboard — API routes, client management, token exchange |
| `run_client.py` | Posting engine — called by cron jobs to post and check replies |
| `personality.py` | Content templates — 6 personality presets with weighted selection |
| `database.py` | SQLite schema and queries — clients, posts, replies, content pools |
| `image_generator.py` | Branded image generation — Tron/Matrix style templates |
| `static/index.html` | Dashboard frontend — dark themed, auto-refresh |
| `docs/` | Documentation (this folder) |

## Current Client

**PDH Web Development** (client ID 1)
- Page ID: 1485703425049521
- Personality: 1 (Professional & Helpful)
- AI replies: enabled, 5/day limit
- Brand style: Tron/Matrix theme (dark bg, green accent)

## Cron Jobs

| Job | Schedule | Purpose |
|-----|----------|---------|
| FB PDH Morning Post | 9:00 UTC daily | Posts to Facebook |
| FB PDH Lunch Post | 13:00 UTC daily | Posts to Facebook |
| FB PDH Evening Post | 19:00 UTC daily | Posts to Facebook |
| FB Check All Replies | Every 2 hours | Checks and replies to comments |
| FB Dashboard Watchdog | Every 5 min | Restarts dashboard if down |
| Facebook Weekly Insights | Weekly | Performance check |

## Cron Job Scripts

Located in `/opt/data/scripts/`:
- `fb-post.sh` — runs `run_client.py 1 post` for PDH
- `fb-watchdog.sh` — checks port 8080, restarts Flask if down

## Database Schema

### clients table
| Column | Type | Notes |
|--------|------|-------|
| id | INT | Primary key |
| name | TEXT | Client business name |
| category | TEXT | Business category |
| page_id | TEXT | Facebook Page ID |
| page_token | TEXT | Permanent Page Access Token |
| active | BOOL | Whether client is active |
| paused | BOOL | Paused (e.g. non-payment) |
| personality_id | INT | FK to personalities table |
| website | TEXT | Client website URL |
| brand_style | JSON | Colours, fonts, logo |
| user_token | TEXT | User access token (legacy) |
| ai_replies_enabled | BOOL | Use AI for comment replies |
| ai_daily_limit | INT | Max AI replies per day |

### posts table
Tracks all posts made — id, client_id, post_id, message, content_type, created_at

### replies table
Tracks comment replies — id, client_id, comment_id, reply_text, created_at

### content_pools table
Per-client custom content — id, client_id, personality_id, name, content_type, message, hashtags, link_comment, enabled

### ai_reply_log table
Tracks AI reply usage — id, client_id, commenter, comment_text, reply_text, tokens_used, created_at

## Facebook App

- **App ID:** 1615665880151707
- **Type:** Business app
- **Permissions:** pages_manage_posts, pages_read_engagement, pages_manage_engagement
- **Mode:** Live
- **API Version:** v18.0

## Token Exchange Flow

1. User provides short-lived user token via dashboard
2. Dashboard exchanges to long-lived user token (60 days)
3. Dashboard exchanges to permanent page token
4. Page token stored in database
5. All API calls use page token

## Security

- All API calls use HTTPS with certificate validation
- Input sanitisation on all user inputs
- Content safety filter (personality.py) checks for prohibited content
- False advertising filter blocks fabricated claims
- Dashboard accessible on local LAN only (no external exposure)
- No secrets in code — tokens stored in database, API keys in .env

## Known Issues

- Cron jobs use UTC timezone (9am UTC = 10am BST in summer)
- OpenRouter free tier has rate limits (HTTP 429) — cron jobs use no_agent mode to avoid this
- fb-post.sh must include client_id and post arguments: `run_client.py 1 post`
