# FB Page Manager — Current State / Handover

Last verified: 2026-11-27 (Europe/London, UTC)

## Live state

- Project: `/home/pi/Projects/fb-page-manager/`; `/projects/fb-page-manager` resolves to it.
- Flask dashboard: native Python process on port 8080; SQLite database at `dashboard.db`. Browser access uses Basic Auth via loopback/SSH or the pinned HTTPS proxy `https://fb-page-bot.haskhomelab.duckdns.org`; direct LAN HTTP is blocked.
- Publishing: n8n workflow `ce3NL4XE9uTtopt6` runs regular posts at 09:00, 13:00, and 19:00 UTC. Weekly video workflow `44NsxZ3HePx4THLW` runs Sunday at 11:00 UTC. Both workflows are active.
- Blog refill: Hermes cron `5014eb68a27c`, `blog-to-facebook`, active at 09:00 and 14:00 UTC. It fills the content pool; it does not publish.
- The three legacy Hermes post jobs remain paused.
- Latest verified schedule state: next blog refill is 2026-11-28 09:00 UTC.

## What changed on 2026-11-27

The blog relevance pipeline in `scripts/blog-to-fb.py` was fixed after discovering a false negative: SiteWon's owner-facing WordPress monitoring article was blocked because its feed categories included `Developers` and `WordPress Plugins`.

The gate now:

- uses title and any supplied summary/description as negative semantic evidence; feed categories, feed names, and URLs are context only;
- requires a practical owner topic plus platform or owner context;
- ranks owner-actionable articles before the one-call, three-article model-review cap;
- labels categories as noisy metadata in the prompt;
- records valid empty `posts` responses as completed editorial decisions, while HTTP/provider/parse errors remain retryable.

Tests: 16 `test_blog_pipeline.py` tests and 7 `test_duplicate_prevention.py` tests passed; `py_compile` and `git diff --check` passed. The worktree already had unrelated uncommitted changes; those were preserved and no commit was made.

## Current content situation

Earlier on Nov 27, n8n's 09:00 and 13:00 regular-post executions both reached Page Manager but received HTTP 400 because the post selector recorded `No fresh content in recent-history window`. That was a deliberate duplicate-prevention skip, not evidence of a Facebook-token failure.

The latest blog refill logs (before the 2026-11-27 code change) showed 30 unread RSS articles, one OpenRouter batch, zero accepted drafts, and zero pool additions. The prior live pool had only two enabled PDH blog articles, both old. No live OpenRouter call or pool write was made after the fix.

A read-only preview against the current feed selected two owner-relevant candidates for future LLM review:

- Article 2095: SiteWon WordPress site monitoring/maintenance.
- Article 2054: WooCommerce buyer-persona guidance for ecommerce decisions.

This preview is not proof that the LLM will accept either item or that a row has been written to the pool.

## Next actions

After the scheduled refill:

1. Read the newest captured output under `/home/pi/.hermes/cron/output/5014eb68a27c/` (use the newest dated `.md` file).
2. Confirm the log shows candidate counts and whether accepted drafts were added; inspect any reported API/parse failure separately from a valid zero-post decision.
3. Read back `content_pools` for client 1 and verify newly enabled rows, timestamps, and content type.
4. Check the next n8n execution and the matching `post_attempts` row. If it skips, use its exact reason; do not retry blindly or bypass duplicate prevention.

Do not run `scripts/blog-to-fb-cron.sh` as a dry-run: it scans and marks RSS items, calls OpenRouter, and may write the production content pool. Running it requires explicit authorization for those side effects. Do not post through Graph API to work around a content-selection skip.

## Known limitations

- The current RSS parser provides titles and feed metadata; summaries/descriptions can be absent.
- Model responses are not retained per article, so historical `no posts generated` logs cannot reveal each rejection rationale.
- The three-item cap can leave relevant candidates unreviewed; the new deterministic ranking prioritizes owner-actionable topics but does not guarantee a draft.
- Content generation and scheduled publishing are separate systems: a successful refill run does not establish that n8n published a post.

## Pointers

- README: `README.md` — pipeline overview and safe-run warning.
- Architecture/automation: `docs/PROJECT_OVERVIEW.md`.
- Feature requirements: `docs/REQUIREMENTS.md`.
- Full project note: `/home/pi/.hermes/Obsidian Vault/projects/fb-page-manager.md`.
- n8n troubleshooting: Hermes skill `n8n-automation`.
- Dashboard/content integration: Hermes skill `social-media`, reference `references/fb-page-manager-integration.md`.
