#!/usr/bin/env python3
"""
Blog-to-Facebook Pipeline - RSS to FB content pool.

Scans RSS feeds in blogwatcher-cli, strictly filters WordPress/WooCommerce
articles for PDH and pool/spa articles for Megaspa, makes at most one small
OpenRouter call for PDH per daily run, and inserts generated Facebook posts
into the per-client content pool.

Audience gating (2026-08-14):
  Stage 1 - kw_match() filters articles by 5-tier priority keyword
    system. Generic terms like "tech", "google", "app", "online",
    "search", "tutorial", "guide", "javascript", "react", "node",
    "python", "ai coding", "ai safety", "cve", "exploit", "zero day"
    no longer match PDH. Replaced with strict WordPress/WooCommerce/
    business vocabulary (web design, web hosting, managed hosting,
    core web vitals, local seo, wcag, gdpr, etc.) that a UK
    small-business audience with a WP site actually cares about.

  Stage 2 - insert() enforces per-client domain lockdown:
    PDH (cid=1) refuses URLs from pool/spa or pure tech-news/dev-tutorial
      feeds; only WP/Woo-aligned URL paths on SitePoint are allowed
      (sitepoint.com/wordpress, /woocommerce, /divi, etc.).
    Megaspa (cid=2) refuses URLs from WP/Woo/business feeds; only pool/
      spa content from poolmagazine.com and marquisspas.com is queued.

The LLM prompt is hardened to make NOPE the default for off-topic
articles, so even a tier-3 technical article that matched the loose
keyword filter (e.g. "css" or "browser") gets rejected by the LLM
rather than queued with forced WP relevance.

Result: PDH now posts Divi/WooCommerce/WordPress/Smashing/SmallBusiness
UK/Startups UK/marketing content. Megaspa gets pool/spa/hot-tub content.
No dev tutorials. No tech-news. No AI funding or valuation drama. No EVs
or air taxis.
"""

import sqlite3, os, sys, json, subprocess, re, requests
from dataclasses import dataclass
from datetime import datetime

BASE_DIR = "/projects/fb-page-manager"
DB_PATH = os.path.join(BASE_DIR, "dashboard.db")
BW = "/opt/data/bin/blogwatcher-cli"
BW_DB = "/home/pi/.hermes/home/.blogwatcher-cli/blogwatcher-cli.db"
OR_URL = "https://openrouter.ai/api/v1/chat/completions"
_KEY_ENV = "OR_API_KEY_FOR_BLOG"

CLIENT_KW = {
    1: {
        # === TIER 1: HIGH PRIORITY — WordPress, WooCommerce, ecommerce, business ===
        "priority": [
            "wordpress",
            # --- WooCommerce & ecommerce ---
            "woocommerce",
            "woocommerce plugin",
            "woocommerce extension",
            "woocommerce shipping",
            "woocommerce payment",
            "woocommerce checkout",
            "shop",
            "online store",
            "ecommerce",
            "ecommerce hosting",
            "ecommerce security",
            "product page",
            "product gallery",
            "shop page",
            "payment gateway",
            "stripe",
            "paypal",
            "digital products",
            "subscription",
            "membership plugin",
            "subscription plugin",
            # --- WordPress deep ---
            "wordpress plugin",
            "wordpress theme",
            "acf",
            "advanced custom fields",
            "gutenberg",
            "block editor",
            "wp block",
            "elementor",
            "divi",
            "wp builder",
            "page builder",
            "fse",
            "full site editing",
            "wordpress hosting",
            "wp engine",
            "siteground",
            "wp cron",
            "wp cli",
            "wordpress security",
            "wp security",
            "wordpress backup",
            "wp backup",
            "wordpress maintenance",
            "wp maintenance",
            "wordpress update",
            "core update",
            "plugin update",
            "theme update",
            "automatic update",
            # --- Business websites ---
            "cms",
            "small business",
            "local business",
            "business website",
            "online presence",
            "startup",
            "entrepreneur",
            "running a business",
            "business online",
        ],
        # === TIER 2: MEDIUM — web dev, hosting, performance, SEO, marketing (business-relevant ONLY) ===
        # Removed generic terms that pulled in TechCrunch startup news ("google", "app",
        # "online", "digital", "search", "algorithm", "update") — these matched every
        # article and produced off-topic posts about EVs, AI valuations, app stores etc.
        "medium": [
            "web design",
            "web development",
            "website design",
            "website development",
            "website builder",
            "website maintenance",
            "hosting",
            "web hosting",
            "managed hosting",
            "domain",
            "domain name",
            "responsive design",
            "mobile friendly",
            "mobile first",
            "seo",
            "search engine optimisation",
            "search engine optimization",
            "local seo",
            "page speed",
            "core web vitals",
            "load time",
            "site speed",
            "conversion rate",
            "conversion optimisation",
            "google analytics",
            "analytics",
            "digital marketing",
            "social media marketing",
            "content marketing",
            "email marketing",
            "newsletter",
            "marketing automation",
            "meta pixel",
            "facebook pixel",
            "tag manager",
            "google tag manager",
            "ux",
            "ui",
            "user experience",
            "accessibility",
            "wcag",
            "a11y",
            "small business website",
            "business website",
        ],
        # === TIER 3: LOW-MEDIUM — directly business/dev-ops-flavored technical topics ===
        # Stripped out generic dev-tutorial terms ("tutorial", "guide", "tips",
        # "javascript", "python", "react", "vue", "nextjs", "tailwind", "frontend",
        # "backend", "app", "browser") — they produced "Build a PDF viewer with
        # PDF.js" posts that PDH's small-business clients don't care about.
        # Only keep dev-flavored terms that have clear business/site relevance.
        "low": [
            "css",
            "html",
            "performance optimisation",
            "performance optimization",
            "site performance",
            "cdn",
            "ssl",
            "https",
            "dns",
            "email hosting",
            "webinar",
            "workshop",
            "responsive images",
            "lazy loading",
            "caching",
            "image optimisation",
            "image optimization",
            "web fonts",
            "google fonts",
            "schema markup",
            "structured data",
            "rich snippets",
        ],
        # === TIER 4: LOW — AI tools ONLY when framed for business/site owners ===
        # Removed "ai coding", "code generation" — pure-developer topics.
        # Kept small-business-friendly AI terms.
        "ai_low": [
            "ai for business",
            "business ai",
            "small business ai",
            "ai tool",
            "ai assistant",
            "ai workflow",
            "ai automation",
            "ai integration",
            "ai powered",
            "ai customer service",
            "support bot",
            "chatbot",
            "ai copywriting",
            "ai content",
            "ai marketing",
            "content generation",
            "chatgpt for business",
            "chatgpt for wordpress",
        ],
        # === TIER 5: VERY LOW OCCASIONAL — security only at the business-website level ===
        # Removed "ai safety", "ai ethics", "ai alignment", "ai governance", "ai regulation",
        # "ai policy" — these match MIT Tech Review AI safety articles that produced
        # off-topic posts. Removed CVE/exploit/zero-day/hack — too developer-flavored.
        # Kept everyday security terms a small business owner would recognise.
        "occasional": [
            "cybersecurity",
            "cyber security",
            "security",
            "website security",
            "site security",
            "wordpress security",
            "woocommerce security",
            "malware",
            "hacked",
            "data breach",
            "data leak",
            "privacy",
            "gdpr",
            "cookie consent",
            "encryption",
            "password",
            "two factor",
            "2fa",
            "mfa",
            "backup",
            "backups",
            "website backup",
            "site backup",
        ],
        # === EXCLUDED ===
        "excl": [
            # Cryptocurrencies and financial speculation
            "crypto", "bitcoin", "nft", "blockchain", "memecoin", "defi", "web3", "ethereum",
            # Gaming consoles
            "gaming", "game review", "console", "playstation", "xbox", "nintendo", "steam deck",
            # Consumer gadgets (phones, wearables, TVs, smart home)
            "smartphone", "iphone", "android phone", "ipad", "tablet",
            "headphones", "earbuds", "smartwatch", "wearable", "fitbit",
            "tv review", "oled", "streaming device", "roku", "fire stick",
            # Pure AI research / AI safety / alignment — articles like "as ai safety
            # concerns mount..." produced NOPE-worthy posts even though they slipped
            # through "ai" loosely.
            "ai safety", "ai ethics", "ai alignment", "responsible ai",
            "ai governance", "ai regulation", "ai policy", "agi",
            # Pure security-research / CVE content — too developer-flavored
            "cve-", "exploit", "zero day", "zero-day", "ransomware as a service",
            # WP/ecommerce competitors
            "shopify", "wix", "squarespace", "webflow", "emdash", "em dash",
            "cloudflare sites", "cloudflare pages", "shopify store",
            # Startup / funding round news — even when they mention "ai" the post is
            # about valuations/exits, not business value
            "raises $", "series a", "series b", "series c", "seed round",
            "valuation", "ipo", "acquisition by", "acquires", "acquired by",
            "lawsuit", "sues", "legal action",
            # EV / auto / transport news
            "ev charger", "ev charging", "electric vehicle", "electric truck",
            "rivian", "tesla", "air taxi", "autonomous vehicle",
            # App store / platform policy drama
            "app store", "google play", "aptoide",
            # Pure social-media-as-a-company news (not marketing advice)
            "bluesky", "reddit karma", "tiktok ban",
            # Healthcare/EHR/medical-app dev (SitePoint clusters these)
            "ehr", "electronic health record", "patient data",
            # Pure dev tutorials that look like SEO bait
            "build a pdf", "build a streaming", "build a chatbot from scratch",
            "time travel", "time machine",
        ],
    },
    2: {"incl": ["hot tub","spa","pool","swim","hydrotherapy","wellness",
            "relaxation","jacuzzi","sauna","steam","water","outdoor living",
            "garden","backyard","patio","hydro massage","bubble","jets","filter",
            "pump","chemical","chlorine","bromine","water care","energy efficient",
            "insulation","cover","heater","maintenance","cleaning","installation"],
        "excl": ["crypto","bitcoin","nft","blockchain"]},
}

def get_key():
    # Read .env file directly
    for p in ["/opt/data/.env"]:
        if os.path.exists(p):
            with open(p) as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"): continue
                    if "OPENROUTER" in s and "API" in s and "=" in s:
                        parts = s.split("=", 1)
                        if len(parts) == 2:
                            v = parts[1].strip()
                            if len(v) > 20:
                                return v
    return None

def bw(args):
    env = os.environ.copy()
    env["PATH"] = "/opt/data/bin:" + env.get("PATH", "")
    env["BLOGWATCHER_DB"] = BW_DB
    r = subprocess.run([BW] + args, capture_output=True, text=True, timeout=60, env=env)
    return r.stdout + r.stderr

def get_articles(max_arts=30):
    out = bw(["articles", "--all"])
    arts = []
    cur = {}
    for line in out.split("\n"):
        s = line.strip()
        if not s: continue
        m = re.match(r'^\[\s*(\d+)\]\s*(\[new\])?\s*(.*)', s)
        if m:
            if cur and cur.get("title"): arts.append(cur)
            cur = {"id": int(m.group(1)), "is_new": bool(m.group(2)), "title": m.group(3).strip()}
            continue
        if cur:
            for pref, key in [("Blog:", "blog"), ("URL:", "url"), ("Published:", "published")]:
                if s.startswith(pref): cur[key] = s[len(pref):].strip(); break
            if s.startswith("Categories:"):
                cur["categories"] = [c.strip() for c in s[len("Categories:"):].split(",")]
    if cur and cur.get("title"): arts.append(cur)
    # Only return new (unread) articles for a fresh daily run
    arts = [a for a in arts if a.get("is_new")]
    return arts[:max_arts]

def kw_match(art, cid):
    rules = CLIENT_KW.get(cid)
    if not rules: return 0
    # Include URL too — TechCrunch puts AI funding news in URLs like
    # /2026/08/12/lovable-confirms-new-13-3b-valuation/ which the title alone
    # doesn't always reveal. Categories are even sparser on some feeds.
    text = f"{art.get('title', '')} {' '.join(art.get('categories', []))} {art.get('url','')}".lower()

    # Check exclusions first
    for w in rules.get("excl", []):
        if w.lower() in text: return 0
    
    # Check tiers in priority order
    tiers = [
        ("priority", 5),
        ("medium", 3),
        ("low", 2),
        ("ai_low", 1),
        ("occasional", 1),
    ]
    # Fallback for old-format configs with "incl" list
    if "incl" in rules:
        for w in rules["incl"]:
            if w.lower() in text: return 3
    
    for key, score in tiers:
        for w in rules.get(key, []):
            if w.lower() in text: return score
    return 0

CLIENT_CONTEXT = {
    1: "PDH Web Development (pdhwebdevelopment.com) - a UK web design agency specialising in WordPress websites and WooCommerce online stores. Paul builds custom WordPress themes, WooCommerce shops, and business websites with hosting, domains, and SEO for local businesses and startups.",
    2: "MegaSpa Hot Tubs (megaspa.uk) - a UK luxury hot tub and swim spa retailer. Sells premium hot tubs, swim spas, hydrotherapy products. Shares hot tub care tips, luxury lifestyle content, wellness advice, and seasonal guides for hot tub owners.",
}

def cleanup_post(text):
    """Remove LLM meta-commentary from generated posts."""
    import re as _re
    text = text.strip()

    # Strip common LLM reasoning/thinking blocks
    # Pattern: lines that start with meta-thinking like "We need to decide...",
    # "Let me...", "Let's...", "I need to...", "This is about...", etc.
    # These often appear before the actual post content
    lines = text.split("\n")
    clean = []
    in_thinking = False
    thinking_end_markers = [
        "---", "***", "**Output:**", "**Post:**", "**Here's the post:**",
    ]
    thinking_starts = [
        r"^we (need|have|should|just|are|re thrilled|re excited)",
        r"^let me",
        r"^let us",
        r"^let's",
        r"^output only",
        r"^no extra text",
        r"^first person business",
        r"^positive hook",
        r"^short facebook",
        r"^i (need|have|should|think|believe)",
        r"^this (article|is|might|could)",
        r"^the article",
        r"^it's (about|clear|worth|not)",
        r"^they ",
        r"^article is",
        r"^relevant",
        r"^not (really|directly|suitable|relevant)",
        r"^could be",
        r"^peripheral",
        r"^make sure",
        r"^use ",
        r"^keep ",
        r"^when ",
        r"^tip:",
        r"^one useful",
        r"^craft",
        r"^write a",
        r"^short facebook",
        r"^positive hook",
        r"^first person",
        r"^uk spelling",
        r"^check out",
        r"^stay tuned",
        r"^user safety",  # Catch "User Safety: safe" etc.
        r"^safety (check|filter|approved)",  # Catch "Safety check passed" etc.
    ]
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.strip("-").strip() == "" and len(s) >= 3:
            continue

        # Detect thinking section start
        lower = s.lower()
        is_thinking_line = False

        # Check explicit end markers — once we see them, start collecting
        if s in thinking_end_markers:
            in_thinking = False
            continue

        # Check if line matches thinking patterns
        for pat in thinking_starts:
            if _re.match(pat, lower):
                is_thinking_line = True
                break

        # Lines that look like internal reasoning (contain "we" + "client" or "article" analysis)
        if _re.search(r"\b(we had a client|who'?d|who told|who called)\b", lower):
            is_thinking_line = True
        if _re.search(r'\b(article is|not suitable|not directly|peripheral)\b', lower):
            is_thinking_line = True
        # Lines about spelling instructions
        if _re.search(r'\b(uk spelling|organisation|favour|realise|optimise|centre|behaviour|licence|programme|customise)\b', lower) and len(s) > 30:
            is_thinking_line = True

        if is_thinking_line:
            in_thinking = True
            continue

        # If we were in thinking, the first non-thinking line is the real content
        if in_thinking and not is_thinking_line:
            in_thinking = False

        clean.append(s)

    result = "\n\n".join(clean)

    # Remove leading meta prefixes
    prefixes = [
        "here's", "here is", "absolutely", "certainly", "of course",
        "sure!", "sure thing", "relevant", "this article is", "this is",
        "i'd be happy", "let me", "hope this", "yes", "yess", "nope",
    ]
    for _ in range(3):
        lower_result = result.lower().lstrip()
        for p in prefixes:
            if lower_result.startswith(p) or lower_result.startswith(p + "\n"):
                result = result[len(p):].lstrip()
                break
        for w in ["yes\n\n", "absolutely\n\n", "here's\n\n", "here is\n\n"]:
            if result.lower().startswith(w):
                result = result[len(w):]
                break

    # Strip any inline link references — they're not clickable on images
    result = _re.sub(r'\s*\(?\s*Link to article:\s*\[.*?\]\(.*?\)\s*\)?\s*', '', result).strip()
    result = _re.sub(r'\s*\(?\s*Link to article:\s*https?://\S+\s*\)?\s*', '', result).strip()

    # Final safety: if result still looks like meta-commentary, return empty
    lower_result = result.lower().strip()
    if lower_result and (
        lower_result.startswith("we need to decide")
        or lower_result.startswith("we need to write")
        or lower_result.startswith("we need to craft")
        or lower_result.startswith("user safety")
        or "not directly relevant" in lower_result[:80]
    ):
        return ""

    # Check for truncated sentences — LLM stopped mid-sentence
    if result and not re.search(r'[.!?…\-—:]$', result.strip()):
        # Check last few chars for emoji (also a valid sentence end)
        last_chars = result.strip()[-2:]
        has_emoji = bool(re.search(r'[\U0001F000-\U0010FFFF]', last_chars))
        if not has_emoji:
            result = result.strip() + "…"

    return result.strip()

BATCH_SIZE = 3  # Strict PDH budget: one small batch per daily run
MAX_PDH_ARTICLES_PER_RUN = 3


PDH_OWNER_TOPIC_TERMS = (
    "monitor", "site health", "site-health", "uptime", "ssl",
    "domain expiry", "domain expiration", "website maintenance",
    "site maintenance", "maintenance", "backup", "backups", "security scan",
    "privacy", "gdpr", "accessibility", "accessible", "page speed", "site speed",
    "slow website", "website cost", "website price", "online presence",
    "abandoned checkout", "checkout", "payments", "payment gateway",
    "product page", "buyer persona", "customer segment", "conversion",
    "shipping", "enquiry", "enquiries", "sales", "orders", "bookings", "local search",
    "local seo", "local visibility",
)


def is_pdh_wordpress_woocommerce_article(art):
    """Return True when article content names a practical owner-facing benefit.

    Feed categories and URLs are weak platform clues only. They must not veto
    useful owner-facing content or substitute for a concrete owner outcome.
    """
    content_fields = [
        art.get("title", ""),
        art.get("summary", ""),
        art.get("description", ""),
    ]
    semantic_text = " ".join(str(value) for value in content_fields if value).lower()
    if not semantic_text:
        return False

    # These are content-level signals, not taxonomy labels. Avoid broad words
    # such as "plugin" or "developer": an owner-facing maintenance article may
    # mention plugin updates or sit in a feed category named "Developers".
    rejected = (
        "ai startup", "ai funding", "venture capital", "electric vehicle",
        "air taxi", "crypto", "bitcoin", "nft", "gaming", "playstation",
        "iphone", "android phone", "app store drama", "social media trends",
        "divi", "elegant themes", "elementor", "release candidate",
        "release notes", "release celebration", "changelog",
        "developer api", "developer documentation", "api reference",
        "for developers", "plugin development", "plugin developers",
        "theme framework", "theme development", "block development",
        "custom block", "javascript", "typescript", "frontend", "backend",
        "css", "html", "php", "cli", "sdk", "code snippet", "source code",
        "github", "repository", "unit test", "debugging",
    )
    if any(term in semantic_text for term in rejected):
        return False

    metadata_fields = [
        " ".join(art.get("categories", []) or []),
        art.get("blog", ""),
        art.get("url", ""),
    ]
    platform_text = semantic_text + " " + " ".join(
        str(value) for value in metadata_fields if value
    ).lower()
    direct_terms = (
        "wordpress", "wordpress.org", "wordpress.com", "wpbeginner",
        "wptavern", "wpmu dev", "wpmudev", "wp mayor", "wpmayor",
        "wp engine", "wp cli", "wp-cli", "gutenberg", "block editor",
        "woocommerce", "woocommerce.com", "woo.com", "woo ", "woo-",
    )
    owner_context_terms = (
        "small business", "business owner", "website owner", "site owner",
        "customers", "customer", "online shop", "online store",
        "business website", "website visitors", "local business",
    )
    has_owner_context = any(term in semantic_text for term in owner_context_terms)
    has_owner_topic = any(term in semantic_text for term in PDH_OWNER_TOPIC_TERMS)
    has_platform_context = any(term in platform_text for term in direct_terms)

    # A platform or priority keyword alone is not enough; require an explicit
    # practical topic in the article text before spending the LLM review budget.
    return has_owner_topic and (has_platform_context or has_owner_context)


def pdh_article_relevance_score(article):
    """Rank eligible PDH articles by owner-actionable topics, then keyword tier."""
    content = " ".join(str(article.get(field, "")) for field in
                        ("title", "summary", "description")).lower()
    topic_hits = sum(term in content for term in PDH_OWNER_TOPIC_TERMS)
    return topic_hits, article.get("_priority", 0)


def select_pdh_articles_with_budget(articles):
    """Return the three strongest owner-relevant items in stable order."""
    eligible = [
        article for article in articles
        if is_pdh_wordpress_woocommerce_article(article)
    ]
    eligible.sort(key=pdh_article_relevance_score, reverse=True)
    return eligible[:MAX_PDH_ARTICLES_PER_RUN]

@dataclass
class BatchResult:
    """Represent either a valid editorial decision or a retryable request failure."""
    ok: bool
    posts: list
    reason: str = ""


def mark_reviewed_articles_read(articles, result, read_article=None):
    """Mark a batch read only after receiving a valid structured model response."""
    if not result.ok:
        return
    if read_article is None:
        read_article = bw
    for article in articles:
        read_article(["read", str(article["id"])])


def llm_process_batch(articles, cname, key):
    """Create candidate posts and distinguish valid rejection from API failure.

    A successful empty ``posts`` list is a completed editorial decision; an
    HTTP, provider, or parse error remains retryable and must not consume items.
    """
    client_desc = CLIENT_CONTEXT.get(1 if cname == "PDH Web Development" else 2, cname)

    # Build articles block for prompt
    parts = []
    for art in articles:
        pid = art.get("_priority", 0)
        if pid >= 5:
            note = "PRIORITY — directly about WordPress/WooCommerce/online business"
        elif pid >= 3:
            note = "GOOD MATCH — web dev/hosting/SEO/digital marketing"
        elif pid >= 2:
            note = "OKAY MATCH — tech news/dev tips"
        elif pid >= 1:
            note = "LOW MATCH — AI/cybersecurity"
        else:
            note = ""
        block = f"--- Article {art['id']} ---\nTitle: {art.get('title','')}\n"
        if art.get("summary"):
            block += f"Summary: {art['summary']}\n"
        if art.get("description"):
            block += f"Description: {art['description']}\n"
        if art.get("categories"):
            block += (
                "Feed categories (noisy metadata; not a reason to reject by itself): "
                f"{', '.join(art['categories'])}\n"
            )
        block += f"URL: {art.get('url','')}\nBlog: {art.get('blog','')}\nRelevance: {note}\n"
        parts.append(block)
    
    sp = f"""You are a social media manager for {cname}. {client_desc}

Below are {len(articles)} articles. For EACH one, decide whether PDH's CLIENTS would find it useful. PDH's clients are UK small-business owners and website owners who want more enquiries, sales, bookings, and customer trust — they are not software developers, plugin authors, tech investors, or AI researchers.

DEFAULT IS TO REJECT. Only post if the article gives a practical, plain-English action or warning that helps an owner run or grow a business website or online shop. Base the decision on the title and any summary/description provided. Feed categories and feed names are noisy metadata; do not reject an otherwise relevant article solely because a category says "Developers" or "Plugins".

REJECT (use NOPE — omit from output) any article that is primarily about:
- Plugin or theme releases, comparisons, installation guides, configuration, or development
- Developer APIs, code, CLI, SDKs, frameworks, JavaScript, CSS, HTML, PHP, block development, or technical documentation
- Developer release notes, changelogs, debugging, or implementation tutorials
- AI startup funding rounds, valuations, IPOs, acquisitions, lawsuits
- AI safety, AI ethics, AI alignment, AI regulation
- Electric vehicles, air taxis, autonomous vehicles, transport infrastructure
- Consumer gadgets, app store drama, gaming, crypto, NFTs
- Generic "tech news" with no website/business-owner angle

KEEP only if the article genuinely helps a UK small-business owner or website owner with:
- Getting more enquiries, sales, bookings, visitors, or customer trust
- Website costs, hosting, domains, backups, speed, privacy, or accessibility explained plainly
- Online shop operations such as payment, shipping, checkout, or product pages
- Practical Facebook/Instagram or email marketing for their business
- Simple website-owner maintenance advice, not developer implementation

A WordPress or WooCommerce mention is not enough. If the main value is for a developer, omit it. A plugin or theme may be mentioned only as part of a plain-English owner warning or maintenance action; never turn a release, tutorial, comparison, or developer reference into a post.

IMPORTANT RULES:
- When in doubt, OMIT — never pad the feed with technical or off-topic content.
- The post must make the practical business-owner benefit clear.
- Do NOT fabricate buying or owning products mentioned in the article.
- Do NOT fabricate client work, client stories, or personal experience.
- Never use "I've found that", "I've just", "As a web developer", "One thing I
  always tell my clients", or "I recommend" — these are fabricated claims.
- Write in UK spelling (favour, colour, organise).
- Each post must be a short, factual Facebook post based on the article content only.

Output ONLY a valid JSON object with this exact structure:
{{"posts": [
  {{"id": <article_id>, "post": "Full Facebook post text here"}},
  ...only include articles that are genuinely useful to PDH clients
]}}

If NO articles are useful, output: {{"posts": []}}"""

    try:
        r = requests.post(OR_URL, headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }, json={
            "model": "openrouter/free",
            "messages": [
                {"role": "system", "content": "You output valid JSON only."},
                {"role": "user", "content": sp + "\n\nArticles:\n" + "\n".join(parts)},
            ],
            "max_tokens": 2000,
            "temperature": 0.7,
        }, timeout=60)
        if r.status_code >= 400:
            reason = f"HTTP {r.status_code} from model provider"
            print(f"  Batch API error: {reason}")
            return BatchResult(ok=False, posts=[], reason=reason)
        data = r.json()
        if not isinstance(data, dict) or "choices" not in data:
            reason = "provider response contained no choices"
            print(f"  Batch API error: {reason}")
            return BatchResult(ok=False, posts=[], reason=reason)
        c = data["choices"][0]["message"].get("content", "").strip()
        if not c:
            reason = "provider returned empty model content"
            print(f"  Batch response error: {reason}")
            return BatchResult(ok=False, posts=[], reason=reason)
        # Extract JSON from response
        json_match = re.search(r'\{.*\}', c, re.DOTALL)
        if not json_match:
            reason = "model response was not valid JSON"
            print(f"  Batch response error: {reason}")
            return BatchResult(ok=False, posts=[], reason=reason)
        result = json.loads(json_match.group())
        if not isinstance(result, dict) or not isinstance(result.get("posts"), list):
            reason = "model JSON did not contain a posts array"
            print(f"  Batch response error: {reason}")
            return BatchResult(ok=False, posts=[], reason=reason)
        allowed_ids = {article["id"] for article in articles}
        results = []
        for post in result["posts"]:
            if not isinstance(post, dict):
                continue
            post_id = post.get("id")
            if isinstance(post_id, str) and post_id.isdecimal():
                post_id = int(post_id)
            if post_id not in allowed_ids:
                continue
            post_text = post.get("post", "").strip()
            if post_text and "NOPE" not in post_text:
                cleaned = cleanup_post(post_text)
                if cleaned:
                    results.append((post_id, cleaned))
        return BatchResult(ok=True, posts=results)
    except Exception as e:
        reason = f"{type(e).__name__}: {e}"
        print(f"  Batch LLM error: {reason}")
        return BatchResult(ok=False, posts=[], reason=reason)

def insert(cid, pid, msg, link):
    # Defense in depth: never insert a blog article without its URL. A post
    # without link_comment gets a "🔗 Full article link in the comments" caption
    # but no comment is ever posted (see run_client.py do_post()).
    if not link or not link.strip():
        print(f"    ! insert() skipped: empty link_comment for client {cid} — article would post with no link")
        return False
    # Domain-level client lockdown so pool-industry articles don't bleed
    # into the PDH (WP/Woo) client. Megaspa (client 2) is the only one that
    # should ever queue Pool Magazine / Marquis content; PDH (client 1) should
    # only queue content from WP/Woo/business/marketing feeds.
    if cid == 1:
        # PDH client only wants WP / WooCommerce / business feeds.
        # Two-layer gating at insert time:
        #   1) If URL is in NON_PDH_DOMAINS (pool/spa or pure tech-news),
        #      reject outright.
        #   2) If URL is on a normally non-target dev-tutorial domain
        #      (sitepoint.com / freecodecamp.org), only allow WP/Woo URL
        #      paths via PDH_URL_ALLOW.
        link_l = link.lower()

        NON_PDH_DOMAINS = (
            # Pool / spa industry — only for Megaspa
            "poolmagazine.com", "blog.marquisspas.com", "marquisspas.com",
            "fluidra", "pentair", "hasa", "skimmer app",
            "poolwerx", "superior wellness", "aquark",
            # Pure tech-news feeds — removed from blogwatcher but kept blocked
            "techcrunch.com", "technologyreview.com",
            "blog.logrocket.com", "davidwalsh.name", "alistapart.com",
        )
        # Allowlist: URLs that are demonstrably relevant to PDH's WP/Woo
        # clients despite living on a "noisy" domain. Matched as substrings.
        PDH_URL_ALLOW = (
            "woocommerce.com/posts",
            "wordpress.org/news",
        )
        # Dev-tutorial domains: blocked unless URL path is explicitly WP/Woo.
        DEV_TUTORIAL_DOMAINS = ("sitepoint.com", "freecodecamp.org")

        if any(d in link_l for d in NON_PDH_DOMAINS):
            print(f"    ! insert() skipped: domain mismatch for PDH (client 1) — {link[:80]}")
            return False
        if any(d in link_l for d in DEV_TUTORIAL_DOMAINS):
            if not any(w in link_l for w in PDH_URL_ALLOW):
                print(f"    ! insert() skipped: dev-tutorial domain for PDH (client 1) — {link[:80]}")
                return False
    if cid == 2:
        # Megaspa (client 2) should only queue hot tub/spa/pool content.
        # Block WP/Woo developer feeds and generic business feeds so they
        # don't leak into the spa audience.
        NON_MEGASPA_BLOCKERS = (
            "elegantthemes.com", "kinsta.com", "wpbeginner.com",
            "wptavern.com", "wpmayor.com", "wpmudev.com",
            "wordpress.org/news", "developer.wordpress.org",
            "woocommerce.com/posts", "developer.woocommerce.com",
            "smashingmagazine.com", "css-tricks.com", "web.dev",
            "smallbusiness.co.uk", "startups.co.uk",
        )
        link_l = link.lower()
        if any(d in link_l for d in NON_MEGASPA_BLOCKERS):
            print(f"    ! insert() skipped: domain mismatch for Megaspa (client 2) — {link[:80]}")
            return False
    conn = sqlite3.connect(DB_PATH)
    existing = conn.execute("SELECT id FROM content_pools WHERE link_comment=? AND client_id=?", (link, cid)).fetchone()
    if existing:
        conn.close(); return False
    conn.execute("INSERT INTO content_pools (client_id,personality_id,name,content_type,message,link_comment,enabled,created_at) VALUES (?,?,?,?,?,?,1,?)",
                 (cid, pid, "blog-auto", "blog_article", msg, link, datetime.now().isoformat()))
    conn.commit(); conn.close()
    return True

def main():
    key = get_key()
    if not key:
        print("ERROR: No OpenRouter key found"); sys.exit(1)
    print(f"=== Blog-to-FB Pipeline ===")
    print(f"Time: {datetime.now().isoformat()}")
    conn = sqlite3.connect(DB_PATH)
    clients = conn.execute("SELECT id,name,personality_id FROM clients WHERE active=1 AND paused=0").fetchall()
    conn.close()
    print(f"Clients: {[c[1] for c in clients]}")
    print("\nScanning...")
    bw(["scan"])
    articles = get_articles(30)
    print(f"Unread: {len(articles)}")
    if not articles: return
    added = 0
    all_art_by_id = {a["id"]: a for a in articles}
    
    # Phase 1: keyword-match all articles for each client
    client_matches = {}  # cid -> [(article, cname, pid), ...]
    for a in articles:
        print(f"\n  [{a.get('id')}] {a.get('title','?')[:60]}")
        for cid, cname, pid in clients:
            priority = kw_match(a, cid)
            if not priority: continue
            print(f"    -> {cname} (p{priority})")
            art_copy = dict(a)
            art_copy["_priority"] = priority
            client_matches.setdefault(cid, []).append((art_copy, cname, pid))
    
    if not client_matches:
        print("No matching articles found.")
        # Still mark articles as read
        for a in articles:
            bw(["read", str(a["id"])])
        return
    
    # Phase 2: process batches per client
    total_api_calls = 0
    for cid, matches in client_matches.items():
        cname = matches[0][1]
        matched_arts = [m[0] for m in matches]
        if cid == 1:
            # Apply the owner-benefit gate before ranking so the small LLM
            # budget is spent on actionable content rather than release noise.
            eligible_arts = [
                article for article in matched_arts
                if is_pdh_wordpress_woocommerce_article(article)
            ]
            eligible_ids = {article["id"] for article in eligible_arts}
            for article in matched_arts:
                if article["id"] not in eligible_ids:
                    bw(["read", str(article["id"])])
            batch = select_pdh_articles_with_budget(eligible_arts)
            print(
                f"\n  [{cname}] Owner-relevant candidates: {len(eligible_arts)} "
                f"of {len(matched_arts)} keyword matches; reviewing {len(batch)}"
            )
            if not batch:
                print(f"  [{cname}] No owner-actionable WordPress/WooCommerce articles")
                continue
            batches = [batch]
        else:
            batches = [matched_arts[i:i+BATCH_SIZE] for i in range(0, len(matched_arts), BATCH_SIZE)]

        for batch_index, batch in enumerate(batches):
            print(f"\n  [{cname}] Batch {batch_index+1}/{len(batches)}: {len(batch)} articles -> LLM...", end=" ")
            batch_result = llm_process_batch(batch, cname, key)
            total_api_calls += 1
            if not batch_result.ok:
                print(f"failed; leaving {len(batch)} article(s) unread for retry ({batch_result.reason})")
                continue

            results = batch_result.posts
            if results:
                for art_id, post_text in results:
                    # Resolve the article URL against this scan so invalid model
                    # IDs cannot create orphaned content-pool entries.
                    art = all_art_by_id.get(art_id)
                    url = (art.get("url") or "").strip() if art else ""
                    if not url:
                        print(f"\n    ! Article {art_id}: no URL resolvable — skipped insert")
                        continue
                    pid = matches[0][2]
                    if insert(cid, pid, post_text, url):
                        added += 1
                        print(f"\n    + Added article {art_id}")
                    else:
                        print(f"\n    - Article {art_id} already exists or failed insert checks")
            else:
                print(f"valid editorial rejection: 0 of {len(batch)} candidates accepted")

            # A valid response completes review even when it rejects every
            # candidate. Transport or parse errors above remain retryable.
            mark_reviewed_articles_read(batch, batch_result)
    
    # Mark any unmatched articles as read too so they don't accumulate
    matched_ids = set()
    for cid, matches in client_matches.items():
        for a, _, _ in matches:
            matched_ids.add(a["id"])
    for a in articles:
        if a["id"] not in matched_ids:
            bw(["read", str(a["id"])])
    
    print(f"\nDone. {added} posts added to content pool ({total_api_calls} API calls).")

if __name__ == "__main__":
    main()
