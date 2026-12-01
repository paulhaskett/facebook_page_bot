# Facebook Content Pipeline Redesign Implementation Plan

> **For Hermes:** Follow the project-development workflow. Do not change production code, schedules, the database, or publish anything until Paul approves this plan and chooses the publication mode.

**Goal:** Replace the exhausted, RSS-dependent content flow with a budget-capped, fact-grounded generator for original engagement posts and reviewable short videos, while retaining relevant article repurposing.

**Architecture:** Keep n8n as the only scheduled publisher. Add a separate producer that composes a small batch only when the approved queue is low: original posts from verified client facts plus a few relevant RSS-derived candidates. Persist all generated assets as disabled drafts first; after review, approved drafts can enter the existing enabled pool. Refactor video generation to produce a previewable asset without uploading directly.

**Tech Stack:** Existing Flask + SQLite app, Python content pipeline, `openrouter/free` for bounded generation, existing Hyperframes/ffmpeg renderer, existing n8n publisher.

---

## Findings and constraints

- `scripts/blog-to-fb.py` is an RSS-to-pool refiller, not an original-content generator. Its `get_articles()` parser currently captures title/blog/URL/date/categories, not article summary/body. The deterministic PDH gate requires both an owner-actionable term and a platform/owner context in this sparse text; the model prompt then defaults to rejection.
- The current refresh reads 30 RSS rows locally but only sends up to three shortlisted items in one model call. Do not send all 30 to the LLM.
- The daily publisher only selects enabled pool items; `pick_client_content()` falls back to a finite personality template library when the client pool has fewer than three items. The 90-post duplicate window now exhausts the PDH text templates. The 32 November calendar rows are disabled and already present in published history.
- `video_gen.py` already scrapes the client website, requests a Hyperframes script, renders frames, and uploads directly when not in `dry_run`. The weekly n8n video flow therefore does not currently create a human-reviewable draft.
- The current SQLite database has only client 1 active and unpaused; client 3 is paused, and historical client-2 pool rows have no matching client. Initial pilot scope is client 1 only; do not activate or repair other clients as part of this redesign.
- The native Flask app runs from the working tree. There are many pre-existing modified and untracked files, including application code and generated media. Preserve them; do not reset, clean, stage, or commit unrelated work. Isolate implementation and verify the exact live-tree merge before any deployment.

## Proposed content mix

Generate a bounded weekly batch from verified business facts and audience needs:

- Practical website-owner tips / short checklists.
- Genuine questions and polls that invite useful replies, not engagement bait.
- Myth/fact posts only when the factual correction has a cited source.
- FAQ explainers based on the client’s actual services and website.
- Promotional posts only from explicitly verified offers and service facts.
- Short caption-led videos/Reels built from the same approved facts; no invented customer stories, performance statistics, prices, guarantees, or urgency.
- RSS repurposing remains optional: use actual descriptions/excerpts where available, shortlist at most three candidates, and spend no LLM call when there are none.

Use one batched text-generation request only when the queue is below a configurable low-water mark; cap output size, calls per run, and retries. Generate no post just to satisfy cadence. Keep the existing publisher schedule unchanged during the pilot.

## Draft contract

Each generated item must carry a stable ID, client ID, format, draft status, copy/caption, source or verified fact references, claim-check result, duplicate key, creation time, and (for video) a local asset path plus preview metadata. Example:

```json
{
  "client_id": 1,
  "kind": "original",
  "format": "question|tip|poll|myth_fact|promo|short_video",
  "status": "draft",
  "copy": "...",
  "fact_refs": ["client-fact-id"],
  "source_refs": [],
  "asset_path": null
}
```

Only an explicit approval action may transition a draft into the existing enabled publishing pool. A rejected or malformed generation must leave no enabled content and must be retryable without duplicating drafts.

## Open decisions required before implementation

1. **Publishing policy:** Default pilot is draft-only. Should approved generated content be manually reviewed before it is enabled, or should a chosen content mix be automatically enabled for n8n’s existing schedule?
2. **Video formats:** Generate both caption-led vertical 9:16 Facebook Reels and square 1:1 feed videos (approximately 20–30 seconds), using one fact-checked script with layout-specific framing. Do not add voiceover/TTS in the first module; it adds another provider/cost path.
3. **Cadence:** Keep current daily post slots and weekly video slot during the first pilot. Do not increase posting frequency until engagement metrics are observed.

## Implementation sequence

### Task 1 — Preserve current state and define approved facts

**Files:**
- Read-only inventory of `/home/pi/Projects/fb-page-manager` git status and diffs; preserve every existing dirty file.
- Create a small client content profile module/table only after selecting the storage contract.

**Steps:**
1. Record the pre-existing working-tree changes and generated assets in a backup/snapshot outside the live tree; do not commit or discard them.
2. Define structured, source-labelled facts for the pilot client: services, audience, geographic scope, verified offers, FAQs, prohibited claims, brand voice, and approved CTAs.
3. Add offline validation that every factual claim in a candidate maps to an approved fact/source reference.

**Acceptance:** No existing changes are lost; facts are explicit and auditable; unsupported metrics/testimonials are rejected.

### Task 2 — Build the bounded producer

**Files likely to change:**
- Create `/home/pi/Projects/fb-page-manager/content_generation.py`.
- Modify `/home/pi/Projects/fb-page-manager/scripts/blog-to-fb.py` to call the producer/shortlist helpers without turning an RSS scan into 30 model inputs.
- Create `/home/pi/Projects/fb-page-manager/test_content_generation.py` and extend `/home/pi/Projects/fb-page-manager/test_blog_pipeline.py`.

**Steps:**
1. Write failing offline tests for an empty queue, low-water trigger, one batched request, maximum call/output budget, and no-call behavior when there are no eligible RSS candidates.
2. Generate a balanced batch of original post briefs/copy from verified facts and the chosen content mix.
3. Add RSS candidates only when the parser has real summary/excerpt text; use a broad relevance shortlist and retain hard exclusions for unsafe/off-audience topics.
4. Return typed outcomes (`generated`, `valid_empty`, `provider_failure`, `invalid_output`) so provider errors are never confused with editorial rejection.
5. Run offline tests with mocked provider responses; do not invoke OpenRouter during tests.

**Acceptance:** A low queue can yield original drafts without RSS; no model call is made for all 30 scanned rows; every request and retry is bounded; generated output is source/fact-linked and deduplicated.

### Task 3 — Add draft persistence and approval

**Files likely to change:**
- `/home/pi/Projects/fb-page-manager/database.py`.
- `/home/pi/Projects/fb-page-manager/app.py`.
- `/home/pi/Projects/fb-page-manager/static/index.html`.
- New tests for draft storage, authorization, approval state transitions, and idempotency.

**Steps:**
1. Add a minimal `content_drafts` table or equivalent explicit draft state; do not overload `enabled=0` without a durable status/claim contract.
2. Add authenticated list/preview/approve/reject routes with CSRF protection for browser mutations; machine routes remain least-privilege.
3. On approval, copy the approved text/asset into the existing publishing pool with a stable idempotency key; rejection never modifies published history.
4. Add a review panel showing content type, full copy, factual basis/source, duplicate check, image/video preview, and approve/reject controls.
5. Test the exact route guards and confirm no draft can publish before approval in draft-only mode.

**Acceptance:** Generated drafts are visible and reviewable, but never eligible for n8n until explicitly approved; repeated approvals cannot create duplicate pool rows.

### Task 4 — Turn video generation into a draft producer

**Files likely to change:**
- `/home/pi/Projects/fb-page-manager/video_gen.py`.
- `/home/pi/Projects/fb-page-manager/app.py` video-generation routes.
- Existing video tests plus new dry-run/draft tests.

**Steps:**
1. Split `generate_video_for_client()` into script generation, rendering, and upload functions; generation returns an asset and metadata without uploading.
2. Build the short script from approved fact references and a selected theme/engagement objective; validate captions, frame count, duration, and unsupported claims.
3. Render both 9:16 Reels and 1:1 feed variants from the same fact-checked script, with layout-specific framing and title-safe areas; store each preview as a disabled draft.
4. Make upload possible only after approval; preserve the existing weekly workflow until the new draft path is explicitly reviewed.
5. Test with mocked network/model dependencies and verify the dry-run path makes no Graph API call.

**Acceptance:** A video can be generated and previewed without posting; upload is a separate approved action; file cleanup and duplicate handling are deterministic.

### Task 5 — Connect scheduling and verify a no-post pilot

**Files likely to change:**
- `/home/pi/Projects/fb-page-manager/scripts/blog-to-fb-cron.sh` (only after approval).
- n8n workflow `ce3NL4XE9uTtopt6` only if a contract change is proven necessary; keep current publishing schedule intact.
- Project docs and operational tests.

**Steps:**
1. Add a queue-low-water check to the existing refill schedule; avoid adding another daily LLM call path.
2. Keep the existing n8n publisher unchanged; it continues publishing only approved/enabled pool items.
3. Run offline and isolated-database tests first; inspect draft previews in the authenticated dashboard.
4. Re-read the exact database state and n8n workflow configuration; do not trigger a live publish workflow during verification.
5. After human approval of sample drafts and policy, enable one pilot batch and verify the resulting Facebook post IDs only when a live post is explicitly authorized.

**Acceptance:** Existing schedules remain stable, generation is budget-bounded, original drafts are produced, no unapproved content is posted, and each posted item is traceable to its source/facts and format.

## Verification commands

Run from `/home/pi/Projects/fb-page-manager` after implementation approval:

```bash
PYTHONDONTWRITEBYTECODE=1 scripts/blog-fb-env/bin/python -m unittest -v test_content_generation test_blog_pipeline test_duplicate_prevention
PYTHONDONTWRITEBYTECODE=1 scripts/blog-fb-env/bin/python -m unittest -v test_post_lock test_dashboard_auth test_dashboard_machine_api
PYTHONDONTWRITEBYTECODE=1 scripts/blog-fb-env/bin/python -m py_compile content_generation.py scripts/blog-to-fb.py video_gen.py app.py
```

Also run a staged/isolated-database integration test proving: queue low-water triggers at most one text-generation request; no article batch means no RSS LLM call; an unapproved video/text draft makes zero Facebook Graph API calls; approving once creates exactly one eligible pool item; the existing n8n workflow does not select disabled drafts.

## Risks and rollback

- The working tree is already dirty and the native Flask app serves it directly. No reset, broad commit, or deployment is allowed until changes are isolated, reviewed, and the existing state is preserved.
- A valid model response may still be low quality. Keep drafts reviewable during the pilot and track accepted/rejected outcomes without discarding provider failures.
- Engagement metrics are hypotheses, not guarantees. Use post IDs and measured comments/reactions/shares to tune the mix; avoid engagement bait.
- Provider calls can consume OpenRouter free-request quota. Keep a one-call daily text cap, a separate one-video-per-week cap, and log token/cost metadata when available.
- Facebook upload is an external side effect. Separate generation, approval, and publication; never use a live publish call as a test.

## Approval gate

No implementation, workflow update, pool write, video upload, or Facebook post has been performed. Review the three open decisions above and approve the plan before code changes begin.
