# WordPress/WooCommerce-Only Facebook Posting and Low-Credit Plan

> **For Hermes:** Implement task-by-task with tests and verify the live queue before enabling the new behaviour.

**Goal:** Make the PDH Facebook pipeline accept only clearly WordPress/WooCommerce content and reduce free-tier AI usage without weakening the existing safety gates.

**Architecture:** Add a strict deterministic allowlist before any OpenRouter request, so unrelated articles never consume an AI call. Limit each scheduled blog run to one small batch and retain the existing domain and insert-time lockdown as defence in depth. Reduce the PDH AI-reply daily budget and remove already-queued off-topic content from its content pool after previewing the exact rows.

**Tech Stack:** Python 3.13, SQLite, pytest/unittest, OpenRouter `openrouter/free`, existing blogwatcher and Facebook Page Manager scripts.

---

## Current findings

- The blog pipeline is `/projects/fb-page-manager/scripts/blog-to-fb.py`.
- It currently matches broader business, hosting, SEO, AI, security, and marketing terms, then sends matched articles to OpenRouter in batches of six.
- The PDH client currently has `ai_replies_enabled=1` and `ai_daily_limit=5` in `dashboard.db`.
- The pipeline can make one or more LLM calls per client per run; the current code reports the number after processing.
- The current database contains recent posts about remote teams, POS systems, social-media trends, and other topics that are not strictly WordPress/WooCommerce.
- The repository has substantial pre-existing uncommitted changes. Do not overwrite or reset them. Before implementation, create a rollback commit containing the current worktree exactly as found, including untracked files, as required by the project workflow.

## Proposed policy

### Allowed for PDH

Only articles with a direct WordPress or WooCommerce relationship should reach the LLM or content pool. The deterministic gate should require one of:

- `wordpress`, `wp-`, `wp `, `wp plugin`, `wp theme`, `gutenberg`, `block editor`, `elementor`, `divi`, `woocommerce`, `woo `, `ecommerce` when clearly tied to WooCommerce/WordPress, `wordpress hosting`, `wp cli`, `wordpress security`, `wordpress backup`, or an explicitly WordPress/WooCommerce URL/domain.

The gate should inspect title, categories, blog/source, URL, and description/summary when available. Bare generic terms such as `hosting`, `seo`, `security`, `ai`, `business`, `marketing`, `css`, `html`, `startup`, `shop`, and `ecommerce` alone must not pass.

### Rejected for PDH

Reject everything else, including general business advice, generic hosting/SEO/AI/security/marketing, developer tutorials unrelated to WordPress/WooCommerce, consumer technology, finance, transport, and social-platform news. Existing domain lockdown and the hardened LLM prompt remain active.

### Credit budget

- Deterministic filtering happens before OpenRouter.
- One OpenRouter call maximum per daily pipeline run, containing at most three highest-priority allowed articles.
- If there are no strict matches, the run makes zero AI calls.
- Keep the LLM response concise with a lower output cap, while retaining JSON validation and rejecting malformed/unknown article IDs.
- Set the PDH AI-reply daily limit from 5 to 2. Template replies remain the fallback once the limit is reached.
- Do not change the separate Megaspa audience rules or enable Twitter/X spending.

## Files affected

- Modify: `/projects/fb-page-manager/scripts/blog-to-fb.py`
  - Add strict `is_pdh_wordpress_woocommerce_article()` gating and tests through a pure function.
  - Replace the broad PDH keyword acceptance path with the strict gate.
  - Sort/select at most three PDH articles and make at most one LLM request per run.
  - Keep insert-time domain lockdown and article URL checks.
  - Update module documentation/comments to describe the narrower policy and credit budget.
- Modify: `/projects/fb-page-manager/test_safety_filter.py` or create a focused test module beside the pipeline if importing the script is unsafe.
  - Add positive cases for WordPress and WooCommerce articles.
  - Add negative cases for general hosting, SEO, AI, social media, business advice, and unrelated technology.
  - Add assertions for the three-article/one-call budget using a mocked request boundary.
- Modify: `/projects/fb-page-manager/README.md`
  - Document that PDH is WordPress/WooCommerce-only and that the pipeline is deliberately capped to preserve free-tier credits.
- Database state: `/projects/fb-page-manager/dashboard.db`
  - After code tests pass, preview queued PDH `content_pools` rows that fail the new strict gate.
  - Delete only those queued, not-yet-posted off-topic rows after verifying the preview. Do not delete published history.
  - Set PDH client `ai_daily_limit` to `2` and verify the row after the update.

## Bite-sized implementation tasks

### Task 1: Create rollback point

Run:

```bash
git add -A && git commit -m "backup before wordpress woocommerce content restriction"
```

Expected: a new commit containing the pre-change worktree; no tracked or untracked work is lost.

### Task 2: Add failing strict-gate tests

Write tests covering:

```python
assert is_pdh_wordpress_woocommerce_article({"title": "WooCommerce checkout update", "url": "https://example.test/post"})
assert is_pdh_wordpress_woocommerce_article({"title": "WordPress backup plugin guide", "url": "https://example.test/post"})
assert not is_pdh_wordpress_woocommerce_article({"title": "How to choose web hosting", "url": "https://example.test/post"})
assert not is_pdh_wordpress_woocommerce_article({"title": "Small business social media trends", "url": "https://example.test/post"})
assert not is_pdh_wordpress_woocommerce_article({"title": "AI startup raises funding", "url": "https://example.test/post"})
```

Run the focused tests and confirm they fail because the strict gate is not implemented.

### Task 3: Implement the deterministic gate

Implement a small pure function with explicit allowlist and generic-term rejection. It must be case-insensitive, tolerate missing fields, and use title/categories/source/URL/summary without making network calls. Preserve article IDs and URLs exactly.

Run the focused gate tests and expect all to pass.

### Task 4: Enforce the per-run credit budget

Change the PDH processing path to:

1. apply the strict gate before building LLM batches;
2. rank by existing priority and retain no more than three articles;
3. call `llm_process_batch()` at most once for PDH;
4. return zero calls when no strict articles survive;
5. retain JSON parsing, URL resolution, `insert()`, and read-marking behaviour.

Add a mocked-request test proving zero calls for no matches and one call for four matches, with only three articles sent.

### Task 5: Reduce reply usage

Update the PDH client’s configured AI daily limit to `2` through the existing database/configuration path, not by hard-coding credentials or secrets. Keep the existing spam filter and template fallback.

### Task 6: Clean the pending queue safely

Run a read-only preview query/script that lists every enabled, unposted PDH content-pool row failing the strict gate, including ID, title/message, and link. Review the exact preview, then delete only those rows. Verify no deleted row exists and no published `posts` row was changed.

### Task 7: Documentation and review

Update README policy text, run syntax checks, focused tests, the full available test suite, and a diff/security review. Ensure no API key, token, or unrelated pre-existing change is altered.

## Verification commands

```bash
cd /projects/fb-page-manager
python3 -m py_compile scripts/blog-to-fb.py
python3 -m pytest -q
python3 - <<'PY'
import sqlite3
c = sqlite3.connect('dashboard.db')
print(c.execute("SELECT id, name, ai_daily_limit FROM clients WHERE id = 1").fetchone())
print(c.execute("SELECT COUNT(*) FROM content_pools WHERE client_id = 1 AND enabled = 1").fetchone())
PY
```

Expected:

- Python compilation succeeds.
- All existing and new tests pass.
- Client 1 reports `ai_daily_limit=2`.
- No enabled PDH queue row fails the strict WordPress/WooCommerce gate.
- A dry-run pipeline with no strict matches reports zero OpenRouter calls; do not publish a live Facebook post as part of verification.

## Risks and trade-offs

- The strict allowlist will reject useful general SEO, hosting, or business articles unless they explicitly relate to WordPress/WooCommerce. This is intentional because the request prioritises known, relevant content over volume.
- Free-tier model availability and credit accounting are controlled by OpenRouter; this plan reduces requests and output tokens but cannot guarantee a particular remaining balance.
- Existing queued content is stateful. Only unposted off-topic queue rows should be removed; published history must remain untouched.
- AI replies and blog generation share the configured provider/key. Reducing both the blog call count and reply limit preserves more free-tier capacity.
