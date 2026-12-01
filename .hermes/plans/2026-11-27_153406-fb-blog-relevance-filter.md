# FB Blog Relevance Filter Fix Implementation Plan

> **For Hermes:** Implement only after Paul approves this plan. Preserve unrelated working-tree changes.

**Goal:** Keep genuinely owner-relevant WordPress/WooCommerce articles from being blocked by feed taxonomy, and prevent irrelevant first-in-feed candidates from consuming the small LLM review budget.

**Architecture:** Keep the existing keyword gate, deterministic audience gate, one-call LLM editorial gate, and insertion-time URL checks. Separate article content from taxonomy metadata for negative decisions; add owner-facing maintenance/e-commerce signals and rank the bounded LLM batch by practical audience fit. Distinguish a valid editorial rejection from an API/parse failure so rejected items are not retried forever, while failures remain retryable. Do not publish anything or call OpenRouter during tests.

**Tech Stack:** Python 3, SQLite fixtures, unittest, project venv at `scripts/blog-fb-env/`.

---

## Current evidence and scope

- `scripts/blog-to-fb.py:is_pdh_wordpress_woocommerce_article()` currently includes categories in its semantic rejection text. The SiteWon monitoring article has categories `Developers` and `WordPress Plugins`, so its site-owner maintenance article is rejected before LLM review.
- The gate currently allows some release/news articles based on WordPress mention and keyword priority. `select_pdh_articles_with_budget()` sorts only by priority and retains feed order, so less owner-relevant entries can occupy the three-article batch.
- A valid LLM response with zero posts and an API/parse failure both currently return `[]`. The caller consequently leaves matched articles unread in the valid-rejection case and repeats the same batch.
- The project has many unrelated pre-existing modified/untracked files, including `scripts/blog-to-fb.py`. Inspect and preserve the current diff; touch only the two target files below. Do not stage or commit unrelated work.

## Files

- Modify: `/home/pi/Projects/fb-page-manager/scripts/blog-to-fb.py`
- Modify: `/home/pi/Projects/fb-page-manager/test_blog_pipeline.py`
- Plan only: `/home/pi/Projects/fb-page-manager/.hermes/plans/2026-11-27_153406-fb-blog-relevance-filter.md`

## Tasks

### Task 1: Add failing regression tests

Add tests to `test_blog_pipeline.py` for:

1. Owner-facing WordPress maintenance content still passes when categories contain `Developers` and `WordPress Plugins` (reproduce the SiteWon false rejection).
2. Developer/API/plugin/theme implementation material and pre-release-only notices remain rejected.
3. Owner-actionable maintenance and e-commerce topics score ahead of generic release/event material when selecting no more than three LLM candidates; specifically include SiteWon-style monitoring and buyer-persona guidance.
4. A valid model response with an empty `posts` list marks those reviewed article IDs as read; API/HTTP/JSON failures do not mark them read, preserving retry behavior.

Run the focused tests first and confirm the new regression tests fail against current code.

### Task 2: Separate semantic evidence from feed metadata

In `scripts/blog-to-fb.py`, retain title, summary, and description as semantic evidence for negative vetoes. Do not reject an article merely because its category labels include generic terms such as `Developers` or `Plugins`. Keep categories available as weak positive platform metadata only; do not let a category alone establish owner benefit. Add owner-facing maintenance terms only where they describe a practical outcome (e.g. uptime, SSL/domain expiry, site health, routine maintenance).

Keep explicit blocks for genuinely developer-facing titles and material (API changes, coding, plugin/theme development, release candidates that are unsafe for production). Do not weaken the final LLM gate or the insertion-time domain policy.

### Task 3: Rank the bounded candidate batch by owner relevance

Keep the single-call cap at three articles. Add a small named scoring helper to `scripts/blog-to-fb.py` that ranks direct owner outcomes (site monitoring/security/uptime, ecommerce buyer/customer insight, checkout/product-page improvement) ahead of release notes, contributor events, generic platform mentions, and business news without website relevance. Use stable sorting so ties preserve feed order. Test both ranking and the three-item cap.

### Task 4: Distinguish editorial rejection from pipeline failure

Give `llm_process_batch()` an explicit, documented result contract that differentiates a successfully parsed editorial result (including zero accepted posts) from transport/API/parse failure. Update `main()` so a validly reviewed batch is marked read even when the model returns no accepted post; leave items unread after an API or parse failure. Emit concise per-run counts for selected, accepted, rejected, and failed candidates, without logging credentials or full model prompts/responses.

### Task 5: Verify without publishing or spending API credit

Run:

```bash
cd /home/pi/Projects/fb-page-manager
scripts/blog-fb-env/bin/python -m unittest -v test_blog_pipeline.py
scripts/blog-fb-env/bin/python -m unittest -v test_duplicate_prevention.py
scripts/blog-fb-env/bin/python -m py_compile scripts/blog-to-fb.py test_blog_pipeline.py
```

Use mocked HTTP responses and isolated temporary SQLite fixtures for model-result/read-state tests. Do not run `scripts/blog-to-fb-cron.sh`, call OpenRouter, post to Facebook, or alter live content-pool rows during verification. Verify the exact current working-tree diff and report any unrelated pre-existing edits as untouched.

## Acceptance criteria

- A SiteWon-like article is no longer vetoed just because taxonomy contains `Developers` or `WordPress Plugins`.
- Clearly developer-only and unsafe release-candidate content remains gated out.
- Owner-actionable articles are more likely to occupy the three-item model-review batch than generic release/event articles.
- Valid editorial rejection is recorded and does not loop the same articles; transient/API/parse failures remain retryable.
- Focused tests and compilation pass; no Facebook post, live pool mutation, or OpenRouter request occurs during verification.

## Risks and tradeoffs

- Keyword-based ranking is intentionally modest; the LLM remains the final editorial gate. Avoid auto-approving content solely because a URL/category mentions WordPress or WooCommerce.
- A valid empty editorial result will mark reviewed items read, preventing repeated spend; preserve retry behavior for malformed or failed model responses.
- The working tree is already dirty. Review and preserve the existing `scripts/blog-to-fb.py` changes rather than replacing the file or staging broad paths.
