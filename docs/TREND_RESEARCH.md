# Facebook Trend Research Digest

## Purpose

The n8n workflow `FB Trend Research Digest - PDH (Review Only)` collects UK Google Trends topics, labels likely matches for PDH Web Development, and keeps the full digest for human review. It is separate from the daily Facebook posting workflow. It does not draft or publish posts, and it does not add items to the content pool.

## Automation

- Workflow ID: `DcIg2oI1Xp0IZjgG`
- Schedule: daily at 07:45 Europe/London
- Source: Google Trends Trending Now RSS for the United Kingdom (`https://trends.google.com/trending/rss?geo=GB`)
- Nodes: Schedule Trigger → RSS Read → Code classifier → authenticated dashboard ingestion
- Review location: FB Page Manager, select PDH Web Development, then open the “Trend research — review only” panel. The n8n editor at `http://192.168.0.77:5678` also retains the successful execution and the output from `Store review-only digest in dashboard`.
- Durable rows are stored in SQLite table `trend_candidates`; repeated topic titles update `last_seen_at` and `seen_count` instead of creating duplicate rows. The n8n execution history may still be pruned by its retention policy.
- Ingestion endpoint: `POST /api/trend-candidates/ingest`, protected by `X-Trend-Ingest-Key`. The 0600 key file is `/home/pi/.hermes/fb-page-manager-trend-ingest.key`; n8n stores the matching value in its encrypted `FB Trend Digest Ingestion` credential. Never print or copy the key into workflow code.
- Read-only API: `GET /api/clients/1/trend-candidates?limit=30`.

The Code-node source is `/home/pi/Projects/fb-page-manager/scripts/n8n-google-trends-digest.js`. Keep that file and the deployed node code in sync. Run its offline tests with:

```bash
cd /home/pi/Projects/fb-page-manager
node --test test_trend_digest.js
venv/bin/python test_trend_candidate_store.py
venv/bin/python test_trend_candidate_api.py
```

## Output and review rules

Each run returns one digest with:

- `potential_fits`: items matching the explicit PDH web-development/small-business relevance terms, marked `potential_fit_needs_review`.
- `unmatched_trends`: other UK search trends, included as context only and explicitly not recommended for a post.
- trend title, approximate search-interest bucket when supplied, timestamp, related news headlines/source/HTTPS URL when available, and the matched terms.
- engagement guidance and links to Meta's relevant guidance.

Google Trends measures Google Search interest, not Facebook demand or expected engagement. A topic match is only a research lead: verify the reporting, check that a truthful and useful connection exists for UK small-business owners, then approve the post copy separately. Do not force a trend into the Page's subject.

The dashboard candidate panel allows a human to approve a potential-fit topic for future drafting, reject it, or reopen a previous decision. These actions only update `review_state` plus the reviewer and timestamp; approval does not create a draft, add to the content pool, or publish. Unmatched topics stay context-only with no approval controls. Basic Auth/CSRF middleware is active. Browser access is accepted through loopback SSH/VS Code forwarding or the pinned HTTPS proxy `192.168.0.9` for `fb-page-bot.haskhomelab.duckdns.org`; direct LAN access remains blocked. The n8n machine client-list response exposes only id/name/active/paused, and scheduled post/video routes reject inactive or paused clients. TLS terminates at the proxy, with HTTP on the trusted LAN hop to this app.

The feed uses a narrow deterministic keyword list and deliberately does not generate copy with an LLM. The Code node has no network, file, database, credential, or publishing access. Only the separate authenticated HTTP Request node writes validated, review-only digest records. The workflow contains no Facebook post node.

## Engagement research notes

Meta's guidance distinguishes meaningful, audience-relevant conversation from engagement bait. Asking for specific comments or votes solely to boost reach can reduce distribution; a genuine question that offers value or relates to a business goal is different. Meta also recommends reviewing cadence, responding to real comments, using suitable visuals, and testing formats against the audience rather than assuming one format always wins.

The Page currently posts three times a day. Treat cadence and format as experiments to review, not proven winners. The limited Page history and current trend feed cannot establish a statistically reliable engagement strategy by themselves.

## First verified run

On 18 November 2026, n8n execution `122` returned 10 UK trend items and 0 direct PDH matches; it inserted ten `context_only` records. Execution `123` reran the same feed, inserted 0 rows, updated all 10 existing topics, and increased their `seen_count` to 2. After timestamp hardening, execution `124` saw a changed feed: it inserted 4 new topics and updated 6; the durable queue now contains 14 topics. All remain context-only, with no direct PDH matches, and none were converted into content. This demonstrates that the feed changes and ingestion is deduplicated, not that the Page has no suitable topics over time.

## Sources

- Google Trends Trending Now help: https://support.google.com/trends/answer/3076011
- Google Trends data limitations: https://support.google.com/trends/answer/4365533
- n8n RSS Read node: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.rssfeedread/
- Meta engagement-bait guidance: https://en-gb.facebook.com/business/help/259911614709806?id=208060977200861
- Meta Page-engagement practices: https://en-gb.facebook.com/business/help/217403715485184
- Meta Page-post practices: https://en-gb.facebook.com/business/help/134641900522571
- Meta ranking signals overview: https://transparency.meta.com/features/explaining-ranking/
