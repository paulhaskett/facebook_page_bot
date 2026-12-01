# Facebook Page Manager — Project Overview

## What This Is

A multi-client Facebook Page management dashboard running on a Raspberry Pi (192.168.0.77). It auto-posts content to client Facebook Pages, replies to comments, and provides a web dashboard for management.

## Architecture
## Architecture
```
Raspberry Pi (192.168.0.77)
├── Flask Dashboard (port 8080) — /projects/fb-page-manager/app.py
├── Automation — n8n publishing workflows + Hermes refill/replies/watchdogs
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
- Publishing: n8n daily regular-post workflow at 09:00, 13:00, and 19:00 UTC; separate weekly video workflow Sunday at 11:00 UTC.

**Megaspa Hot Tubs** (client ID 2) — UK Hot Tub & Swim Spa Retailer
- Personality: configurable
- Publishing: n8n daily regular-post workflow at 09:00, 13:00, and 19:00 UTC; separate weekly video workflow Sunday at 11:00 UTC.
- Pool/spa content gated to this client (see Blog-to-FB Pipeline section)

## Scheduled Automation

| Owner | Job | Schedule (UTC) | Purpose |
|---|---|---|---|
| n8n | FB Daily Post Rotation | 09:00, 13:00, 19:00 daily | Calls the Page Manager post API for active, unpaused clients |
| n8n | FB Weekly Video Post | Sunday 11:00 | Generates and posts a video for active, unpaused clients |
| Hermes cron | Blog-to-Facebook Pipeline | 09:00 and 14:00 daily | Scans RSS and refills the content pool; does not publish |
| Hermes cron | FB Check All Replies | Every 2 hours | Checks and replies to comments |
| Hermes cron | Daily Follower Tracking | 08:00 daily | Snapshots follower/post metrics |
| Hermes cron | FB Dashboard Watchdog | Every 5 minutes | Checks/restarts Flask if down |

The three legacy Hermes Facebook posting jobs remain paused. n8n is the sole
scheduled publisher. The blog refill and publishing schedules are separate: a
successful refill run does not prove a post was published.

## Cron Job Scripts

Located in `/projects/fb-page-manager/scripts/`:
- `fb-post-all.sh` — legacy Hermes publisher; its three scheduled jobs are paused
- `fb-replies-all.sh` — Hermes reply checks, every 2 hours
- `blog-to-fb.sh` / `blog-to-fb-cron.sh` — Hermes blog pool refill, 09:00 and 14:00 UTC
- `track-fb-performance.sh` — daily follower + post-metric snapshot
- `fb-watchdog.sh` — checks port 8080, restarts Flask if down

Scheduled publishing is in n8n; see the table above.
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
- Dashboard access is Basic-Auth protected through loopback/SSH or the pinned HTTPS reverse proxy; the app port is not directly internet-facing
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
`blogwatcher-cli`, keyword-matches articles to active clients, batches eligible
candidates through OpenRouter (`openrouter/free`), and inserts accepted drafts
into the per-client content pool. It runs at 09:00 and 14:00 UTC via
`blog-to-fb-cron.sh`; it does not publish.

### Current relevance-gate behavior (updated 2026-11-27)

The pipeline still scans RSS and uses one bounded OpenRouter call, but the
November 25 recovery left a false-negative path: article categories such as
`Developers` and `WordPress Plugins` were included in semantic rejection text.
This incorrectly blocked the SiteWon site-monitoring article even though its
title described useful WordPress maintenance for site owners. The earlier
high-priority admission also let release/news items consume the small LLM batch.

The current implementation in `scripts/blog-to-fb.py`:

- applies negative semantic checks to title and any actual summary/description;
  categories, feed names, and URLs are contextual hints, not vetoes;
- requires a practical owner topic (monitoring, maintenance, uptime, SSL/domain
  expiry, backups, checkout, buyer personas, product pages, etc.) plus platform
  or owner context;
- ranks owner-actionable articles before applying the three-article, one-call
  budget; WordPress mentions and priority keywords alone are insufficient;
- tells the LLM not to reject solely on feed-category labels;
- distinguishes a valid empty `posts` response from HTTP/provider/parse errors.
  Successfully reviewed batches are marked read; failed calls stay retryable.

The current `get_articles()` parser reads titles and feed metadata; summaries
and descriptions may be absent. The LLM response is not retained per article,
so a `0 posts generated` result does not establish why each candidate was
rejected. Do not label items as LLM-rejected unless they were in the submitted
batch.

Verification on 2026-11-27: 16 pipeline tests and 7 duplicate-prevention tests
passed; compilation and `git diff --check` passed. A read-only preview of the
current 30 unread articles found 30 keyword matches and two owner-relevant LLM
candidates: SiteWon WordPress monitoring and WooCommerce buyer-persona guidance.
No live OpenRouter request or pool mutation was made after this change. The next
refill run is scheduled for 2026-11-28 09:00 UTC; verify its output and newly
enabled pool rows before relying on a scheduled post.

## Audience Gating (2026-08-14)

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

## Resolved Issues

- **Literal `\n` in posts (2026-11-19):** one `personality.py` story template
  used `\\n` (double backslash), which Python renders as the characters
  backslash+n and Facebook prints verbatim. Corrected the template and added
  normalisation in `run_client.py` `cleanup_post_text()` (all automated posts)
  and `app.py` `normalise_line_breaks()` (`/post-manual`, `/content-pools`).
  Diagnostic: `SELECT count(*) FROM posts WHERE message LIKE '%'||char(92)||'n%';`
  should return 0. Editing `app.py` requires `bash scripts/restart.sh`.

## Known Issues

- Cron jobs use UTC timezone (9am UTC = 10am BST in summer)
- OpenRouter free tier has rate limits (HTTP 429) — cron jobs use no_agent mode to avoid this
- fb-post.sh wrappers must include client_id and post arguments: `run_client.py 1 post`
