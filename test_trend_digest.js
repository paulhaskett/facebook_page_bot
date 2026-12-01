/*
 * test_trend_digest.js
 *
 * Offline tests for the exact JavaScript body deployed in n8n's trend digest.
 * Running the source with a stub $input verifies classification without HTTP,
 * filesystem, database, workflow, or Facebook side effects.
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const sourcePath = path.join(__dirname, "scripts", "n8n-google-trends-digest.js");
const source = fs.readFileSync(sourcePath, "utf8");

/** Execute the n8n Code-node source against fixture RSS rows. */
function runDigest(rows) {
  const execute = new Function("$input", source);
  const output = execute({ all: () => rows.map((json) => ({ json })) });
  assert.equal(output.length, 1);
  return output[0].json;
}

test("classifies audience-relevant terms and preserves trend metadata", () => {
  const digest = runDigest([
    {
      title: "UK small business cyber security",
      pubDate: "Wed, 18 Nov 2026 05:10:00 -0800",
      "ht:approx_traffic": "2,000+",
      "ht:news_item_title": ["Small businesses warned about phishing"],
      "ht:news_item_source": ["BBC"],
      "ht:news_item_url": ["https://www.bbc.co.uk/news/example"],
    },
  ]);

  assert.equal(digest.client, "PDH Web Development");
  assert.equal(digest.client_id, 1);
  assert.equal(digest.total_trends, 1);
  assert.equal(digest.potential_fit_count, 1);
  assert.equal(digest.potential_fits[0].status, "potential_fit_needs_review");
  assert.deepEqual(digest.potential_fits[0].matched_terms, [
    "small business",
    "cyber security",
    "phishing",
  ]);
  assert.equal(digest.potential_fits[0].news_context[0].source, "BBC");
  assert.equal(
    digest.potential_fits[0].news_context[0].url,
    "https://www.bbc.co.uk/news/example",
  );
  assert.equal(digest.publishing_enabled, false);
  assert.equal(digest.engagement_guidance_sources.length, 4);
  assert.match(digest.engagement_guidance, /reduce distribution/i);
});

test("keeps unrelated popular topics as context, not post recommendations", () => {
  const digest = runDigest([{ title: "Celebrity and football results" }]);
  assert.equal(digest.potential_fit_count, 0);
  assert.equal(digest.unmatched_trends[0].status, "unmatched_context_only");
  assert.match(digest.unmatched_trends[0].editorial_note, /do not turn into a post/i);
});

test("supports nested RSS news item objects and rejects non-HTTPS links", () => {
  const digest = runDigest([
    {
      title: "Retail update",
      news_item: [
        {
          "ht:news_item_title": "Black Friday online store preparation",
          "ht:news_item_source": "Retail Gazette",
          "ht:news_item_url": "http://example.com/not-https",
        },
      ],
    },
  ]);
  assert.equal(digest.potential_fit_count, 1);
  assert.equal(digest.potential_fits[0].news_context[0].source, "Retail Gazette");
  assert.equal(digest.potential_fits[0].news_context[0].url, "");
});

test("returns a reviewable empty digest when the RSS feed has no items", () => {
  const digest = runDigest([]);
  assert.equal(digest.total_trends, 0);
  assert.deepEqual(digest.potential_fits, []);
  assert.deepEqual(digest.unmatched_trends, []);
  assert.equal(digest.publishing_enabled, false);
});
