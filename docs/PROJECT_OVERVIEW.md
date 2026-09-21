# Facebook Page Manager — Project Overview

## What This Is

A multi-client Facebook Page management dashboard running on a Raspberry Pi (192.168.0.77). It auto-posts content to client Facebook Pages, replies to comments, and provides a web dashboard for management.

## Architecture
## Architecture
```
Raspberry Pi (192.168.0.77)
├── Flask Dashboard (port 8080) — /projects/fb-page-manager/app.py
├── Cron Jobs (7 total) — posting, replies, watchdog, blog pipeline, performance
├── SQLite Database — /projects/fb-page-manager/dashboard.db
├── Personality Engine — /projects/fb-page-manager/personality.py
├── Posting Script — /projects/fb-page-manager/run_client.py
├── Image Generator — /projects/fb-page-manager/image_gen.py
├── Video Generator — /projects/fb-page-manager/video_gen.py (Hyperframes pipeline)
├── WooCommerce Scraper — /projects/fb-page-manager/woocommerce.py
├── Brand Scraper — /projects/fb-page-manager/brand_scraper.py
├── Blog Pipeline — /projects/fb-page-manager/scripts/blog-to-fb.py
└── Scripts — /projects/fb-page-manager/scripts/*.sh
```

## Key Files
| File | Purpose |
|------|---------|
| `app.py` | Flask web dashboard — API routes, client management, token exchange |
| `run_client.py` | Posting engine — called by cron jobs to post and check replies |
| `personality.py` | Content templates — 6 personality presets with weighted selection |
| `database.py` | SQLite schema and queries — clients, posts, replies, content pools |
| `image_gen.py` | Branded image generation — Tron/Matrix + product/template designs |
| `video_gen.py` | Hyperframes video pipeline — scrape → LLM script → ffmpeg render → upload |
| `woocommerce.py` | WooCommerce shop scraper — detects WC, finds shop page, scrapes products |
| `brand_scraper.py` | Scrapes brand colours/logos from client websites |
| `static/index.html` | Dashboard frontend — dark themed, auto-refresh |
| `scripts/blog-to-fb.py` | Blog-to-FB pipeline — RSS → keyword match → LLM batch → content pool |
| `docs/` | Documentation (this folder) |

## Current Clients

**PDH Web Development** (client ID 1) — UK Web Design Agency
- Page ID: see database (clients table)
- Personality: 1 (Professional & Helpful)
- AI replies: enabled, 5/day limit
- Brand style: Tron/Matrix theme (dark bg, accent)
- Cron: scheduled posts via `fb-post-all.sh` at 9am/1pm/7pm UTC

**Megaspa Hot Tubs** (client ID 2) — UK Hot Tub & Swim Spa Retailer
- Personality: configurable
- Cron: scheduled posts via `fb-post-all.sh` at 9am/1pm/7pm UTC
- Pool/spa content gated to this client (see Blog-to-FB Pipeline section)

## Cron Jobs
| Job | Schedule | Purpose |
|-----|----------|---------|
| FB Morning Post | 9:00 UTC daily | Posts to all active clients |
| FB Lunch Post | 13:00 UTC daily | Posts to all active clients |
| FB Evening Post | 19:00 UTC daily | Posts to all active clients |
| FB Check All Replies | Every 2 hours | Checks and replies to comments |
| Blog-to-Facebook Pipeline | 9:00 UTC daily | Scans RSS, generates posts, fills content pool |
| Daily Follower Tracking | 8:00 UTC daily | Snapshots follower/post metrics |
| FB Dashboard Watchdog | Every 5 min | Restarts dashboard if down |
| Facebook Weekly Insights | Weekly | Performance summary report |

## Cron Job Scripts

Located in `/projects/fb-page-manager/scripts/` (symlinked from
`/opt/data/scripts/` for Hermes cron resolution):
- `fb-post-all.sh` — runs `run_client.py` `post` for every active client
- `fb-replies-all.sh` — runs `run_client.py` `check_replies` for every client
- `blog-to-fb.sh` / `blog-to-fb-cron.sh` — runs the blog pipeline
- `track-fb-performance.sh` — daily follower + post-metric snapshot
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
- **Global content safety filter** (`personality.py` → `check_content_safety()`) — applies to ALL clients, ALL personalities, and ALL content types with no exceptions
- False advertising filter blocks ALL fabricated client anecdotes, fake statistics, absolute guarantees, and fake urgency
- Every post is checked before publishing — if all 5 content attempts fail the safety check, the post is skipped
- Dashboard accessible on local LAN only (no external exposure)
- No secrets in code — tokens stored in database, API keys in .env

## Content Safety (Global)

All content passes through a global safety filter before posting. This cannot be bypassed by any client or personality setting.

**What gets blocked:**
- Hate speech, sexual content, violence, scams, drugs, misinformation
- Excessive caps, emoji, or word repetition
- Fabricated client stories or testimonials (ANY anecdote framed as a real client experience)
- Unverifiable statistics, absolute guarantees, fake urgency

**How it works in `do_post()`:**
1. Pick a candidate from the content pool
2. Run `check_content_safety()` — if it passes, post it
3. If blocked, try up to 5 alternative picks
4. If all 5 fail, skip the post entirely
5. Blocked content is never posted under any circumstances

## Blog-to-Facebook Pipeline

The blog pipeline (`scripts/blog-to-fb.py`) scans RSS feeds in
`blogwatcher-cli`, keyword-matches articles to active clients, batches
them through OpenRouter (`openrouter/free`), and inserts the generated
Facebook posts into the per-client content pool. Runs once daily at
9am UTC via `blog-to-fb-cron.sh`.

### Audience Gating (2026-08-14)

The pipeline enforces relevance at two stages so PDH's clients see
only WordPress/WooCommerce/business content (not generic tech news)
and Megaspa's audience sees only pool/spa/hot-tub content:

1. **Keyword filter** (`kw_match()`) — 5-tier priority vocabulary
   (`priority`, `medium`, `low`, `ai_low`, `occasional`) plus an
   extensive `excl` list. Generic dev-tutorial terms
   (`tutorial`, `javascript`, `react`, `python`, `node`, `cve`,
   `exploit`, `zero day`, `ai safety`, `ai ethics`, etc.) were
   removed in favour of strict WP/Woo/business vocabulary
   (`web design`, `web hosting`, `managed hosting`,
   `core web vitals`, `local seo`, `wcag`, `gdpr`, etc.).
2. **Domain insert-time lockdown** (`insert()`) — PDH (cid=1)
   blocks pool/spa URLs outright and only allows WP/Woo URL paths
   on normally non-target dev-tutorial domains
   (e.g. `sitepoint.com/wordpress`, `/woocommerce`, `/divi`).
   Megaspa (cid=2) blocks WP/Woo/business URLs outright; only
   pool/spa content from Pool Magazine and Marquis Hot Tubs is
   queued.
3. **Hardened LLM prompt** — Even if a tier-3 technical article
   matched the loose keyword filter, the system prompt now makes
   NOPE the default for off-topic articles, so the LLM rejects them
   rather than queueing forced-relevance content.

### Removed Source Feeds (2026-08-14)

TechCrunch, FreeCodeCamp, SitePoint, MIT Technology Review,
LogRocket, David Walsh, A List Apart — all replaced/made redundant
with stricter keyword rules + domain lockdown.

### Active Source Feeds (17)

- **WordPress / WooCommerce** (PDH): WordPress.org News, WordPress
  Dev Blog, WPBeginner, WPTavern, WPMayor, WPMUDEV, WooCommerce
  Blog, WooCommerce Dev, Kinsta Blog, Elegant Themes (Divi)
- **Web design / small business** (PDH): Smashing Magazine,
  CSS-Tricks, web.dev, SmallBusiness UK, Startups UK
- **Pool / spa** (Megaspa): Pool Magazine, Marquis Hot Tubs Blog

### Verification

An ad-hoc verification script (`/tmp/hermes-verify-blog-to-fb-*.py`,
cleaned up after each run) exercises both Stage 1 (`kw_match`) and
Stage 2 (`insert`) gates against a temp SQLite DB. 31 cases pass, 0
fail across PDH-allowed/PDH-blocked/Megaspa-allowed/Megaspa-blocked
branches.

## Known Issues

- Cron jobs use UTC timezone (9am UTC = 10am BST in summer)
- OpenRouter free tier has rate limits (HTTP 429) — cron jobs use no_agent mode to avoid this
- fb-post.sh wrappers must include client_id and post arguments: `run_client.py 1 post`
