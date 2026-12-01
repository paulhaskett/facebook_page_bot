/*
 * scripts/n8n-google-trends-digest.js
 *
 * n8n Code-node body for turning the UK Google Trends RSS items into a
 * review-only topic digest for PDH Web Development.
 *
 * Why this is a classifier, not an AI writer: Google Trends is search-interest
 * evidence, not proof of Facebook engagement. A narrow, auditable keyword gate
 * labels plausible audience fits; a human must verify context and approve copy.
 *
 * Invariants: no network calls, file/database writes, credential access, or
 * Facebook publishing. Feed text is untrusted data and is never treated as
 * instructions. Unmatched trends are retained only as clearly labelled context.
 */

const SOURCE_FEED = "https://trends.google.com/trending/rss?geo=GB";
const SOURCE_PAGE = "https://trends.google.com/trending?geo=GB";
const CLIENT_NAME = "PDH Web Development";

// These explicit terms capture the Page's owner-facing topics, not generic tech.
const AUDIENCE_TERMS = [
  "small business",
  "small-business",
  "web design",
  "website",
  "wordpress",
  "woocommerce",
  "web hosting",
  "hosting provider",
  "domain name",
  "e-commerce",
  "ecommerce",
  "online shop",
  "online store",
  "cyber security",
  "cybersecurity",
  "cyber attack",
  "cyber attacks",
  "cyber crime",
  "ransomware",
  "phishing",
  "local seo",
  "search engine optimisation",
  "digital marketing",
  "black friday",
  "cyber monday",
  "small business saturday",
];

/** Normalize text for deterministic keyword comparison without changing output. */
function normalizeText(value) {
  return String(value || "").toLocaleLowerCase("en-GB").replace(/\s+/g, " ").trim();
}

/** Return an array for RSS parser fields that may be missing, scalar, or repeated. */
function asArray(value) {
  if (value === undefined || value === null || value === "") return [];
  return Array.isArray(value) ? value : [value];
}

/** Read a named property from RSS fields with or without the XML namespace prefix. */
function readField(record, fieldName) {
  if (!record || typeof record !== "object") return "";
  return record[fieldName] || record[`ht:${fieldName}`] || "";
}

/** Keep only HTTPS story links; the feed itself remains the source of record. */
function safeHttpsUrl(value) {
  try {
    const parsed = new URL(String(value || ""));
    return parsed.protocol === "https:" ? parsed.toString() : "";
  } catch (_error) {
    return "";
  }
}

/** Extract article context when the RSS parser exposes Google news_item fields. */
function extractNewsStories(item) {
  const nested = asArray(readField(item, "news_item"));
  const stories = nested
    .filter((entry) => entry && typeof entry === "object")
    .map((entry) => ({
      title: String(readField(entry, "news_item_title") || entry.title || "").trim(),
      source: String(readField(entry, "news_item_source") || entry.source || "").trim(),
      url: safeHttpsUrl(readField(entry, "news_item_url") || entry.url),
    }))
    .filter((story) => story.title || story.url);

  // Some RSS parsers expose repeated namespaced children as parallel arrays.
  if (stories.length === 0) {
    const titles = asArray(readField(item, "news_item_title"));
    const sources = asArray(readField(item, "news_item_source"));
    const urls = asArray(readField(item, "news_item_url"));
    const count = Math.max(titles.length, sources.length, urls.length);
    for (let index = 0; index < count; index += 1) {
      const story = {
        title: String(titles[index] || "").trim(),
        source: String(sources[index] || "").trim(),
        url: safeHttpsUrl(urls[index]),
      };
      if (story.title || story.url) stories.push(story);
    }
  }
  return stories;
}

/** Map one RSS row into an audience-labelled item; no relevance is inferred. */
function classifyTrend(item, observedAt) {
  const title = String(item.title || "").trim();
  const newsStories = extractNewsStories(item);
  const searchableText = normalizeText(
    [title, ...newsStories.map((story) => story.title)].join(" "),
  );
  const matchedTerms = AUDIENCE_TERMS.filter((term) =>
    searchableText.includes(normalizeText(term)),
  );

  return {
    topic: title,
    client: CLIENT_NAME,
    status: matchedTerms.length ? "potential_fit_needs_review" : "unmatched_context_only",
    matched_terms: matchedTerms,
    approximate_search_interest: String(
      readField(item, "approx_traffic") || "not provided",
    ),
    trend_published_at: String(item.pubDate || item.isoDate || ""),
    observed_at: observedAt,
    news_context: newsStories,
    source: "Google Trends Trending Now RSS (United Kingdom)",
    source_feed_url: SOURCE_FEED,
    source_page_url: SOURCE_PAGE,
    editorial_note: matchedTerms.length
      ? "Check the linked reporting and connect it to a verified, useful action for UK small-business owners. Do not force a connection or publish without approval."
      : "No direct match to this Page's topic rules. Keep for context only; do not turn into a post based on trend status alone.",
  };
}

/** Build one execution record so the whole feed can be reviewed together in n8n. */
function buildDigest(items, observedAt) {
  const trends = items.map((item) => classifyTrend(item, observedAt));
  const potentialFits = trends.filter(
    (trend) => trend.status === "potential_fit_needs_review",
  );
  return {
    report_type: "review_only_trend_digest",
    client_id: 1,
    client: CLIENT_NAME,
    observed_at: observedAt,
    source_feed_url: SOURCE_FEED,
    total_trends: trends.length,
    potential_fit_count: potentialFits.length,
    potential_fits: potentialFits,
    unmatched_trends: trends.filter(
      (trend) => trend.status === "unmatched_context_only",
    ),
    publishing_enabled: false,
    engagement_guidance:
      "Prioritize original, useful, audience-specific content and genuine questions tied to a business purpose. Meta warns that asking for specific comments or votes solely to boost reach can reduce distribution; vary formats, post at a measured cadence, and reply to real comments. Test results rather than assume a universal winner.",
    engagement_guidance_sources: [
      {
        label: "Meta: avoid engagement bait",
        url: "https://en-gb.facebook.com/business/help/259911614709806?id=208060977200861",
      },
      {
        label: "Meta: Facebook Page engagement best practices",
        url: "https://en-gb.facebook.com/business/help/217403715485184",
      },
      {
        label: "Meta: Page post best practices",
        url: "https://en-gb.facebook.com/business/help/134641900522571",
      },
      {
        label: "Meta: ranking signals overview",
        url: "https://transparency.meta.com/features/explaining-ranking/",
      },
    ],
    limitation:
      "Google Trends reports Google Search interest, not Facebook demand or expected Page engagement. Every topic and source needs human review.",
  };
}

const rssItems = $input.all().map((entry) => entry.json || {});
const observedAt = new Date().toISOString();
return [{ json: buildDigest(rssItems, observedAt) }];
