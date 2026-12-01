# PDH Web Development — November 2026 Content Calendar

Campaign: "Black Friday Site Reset"
Objective: turn pre-Christmas browsing into web-design + hosting enquiries; position PDH as the local UK expert. No invented discounts or pricing — promo copy invites contact, references the existing "free website review" offer.
Audience: UK small-business owners (trades, local services, small e-commerce).
Loaded into content_pools for client 1 (PDH Web Development), name `calendar-nov2026`, 32 posts. Mix: tech_tip 10, engagement 7, promo 9, story 3, myth 3.

| Week | Dates | Theme | Content |
|------|-------|-------|---------|
| 1 | 2–8 Nov | Site health | speed, contact form, SSL, backups, plugins, mobile-first (tech_tip + engagement + myth) |
| 2 | 9–15 Nov | Trust & proof | myth-busting, recovering a vanished developer, fair pricing, privacy (story + myth + engagement) |
| 3 | 16–22 Nov | Prep for the rush | checkout testing, hosting review, SEO basics (tech_tip + engagement + promo) |
| 4 | 23–29 Nov | Black Friday week | heavier cadence: promo + urgency + engagement + hosting tips |
| 5 | 30 Nov | Cyber Monday | final push, 2 promo posts |

## Publishing caveat — RESOLVED 17 Oct 2026

`run_client.py` `pick_client_content()` used to hard-prioritise `blog_article` pool items over every other type, so the daily blog-to-fb refill (up to 3/day, never removed) drowned all other content. Fixed: selection is now type-weighted via `get_content_weights()` (personality + time-of-day + engagement boost), with `blog_article` given a fixed minority weight of 15. A type is picked by weight first, then a random item of that type — so a large backlog of one type can no longer dominate. Verified: 400 sample picks distributed blog_article ~11%, tech_tip ~27%, engagement ~27%, story ~18%, promo ~14%, myth ~4%.
