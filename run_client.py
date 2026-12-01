#!/usr/bin/env python3
"""Run a Facebook operation for a specific client. Called by cron jobs."""
import sys
import os
import json
import random
import requests
import sqlite3
import time as time_module
from datetime import datetime
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "dashboard.db")
GRAPH_URL = "https://graph.facebook.com/v18.0"
# Three posts/day × 30 days gives a practical duplicate-avoidance horizon.
RECENT_POST_HISTORY_LIMIT = 90

# Import personality engine
sys.path.insert(0, BASE_DIR)
from personality import (
    pick_content_weighted, check_content_safety, get_content_for_personality,
    get_content_weights, exclude_recent_content
)
from database import get_client, get_recent_posts, log_post, log_post_attempt, log_twitter_post, get_content_pools, get_personality, record_post_metrics, get_db
from post_lock import PostAlreadyInProgress, PostLockUnavailable, client_post_lock
import re as _re_module

# xurl path for Twitter/X posting
XURL_PATH = os.path.join(BASE_DIR, "xurl")


def _crosspost_to_twitter(client, message, fb_post_id=""):
    """Cross-post to Twitter/X if the client has it enabled.
    Returns (success, tweet_id_or_reason)."""
    if not client.get("twitter_crosspost") and not client.get("twitter_enabled"):
        return False, "Twitter crosspost not enabled"
    if not os.path.exists(XURL_PATH):
        print(f"[{client['name']}] Twitter: xurl CLI not found at {XURL_PATH}")
        return False, "xurl not installed"

    import subprocess
    try:
        # Check auth status first
        r = subprocess.run([XURL_PATH, "auth", "status"], capture_output=True, text=True, timeout=10)
        if r.returncode != 0 or "No apps registered" in r.stdout:
            print(f"[{client['name']}] Twitter: xurl not authenticated")
            return False, "xurl not authenticated"

        # Strip link-in-comment hints for Twitter (links in main tweet body are fine on X)
        tweet_text = message
        if "\n\n🔗 Full article link in the comments" in tweet_text:
            tweet_text = tweet_text.replace("\n\n🔗 Full article link in the comments", "")

        # Truncate for Twitter's 280-char limit (or 4000 for verified)
        if len(tweet_text) > 4000:
            tweet_text = tweet_text[:3997] + "..."

        # Post to Twitter
        r = subprocess.run(
            [XURL_PATH, "post", tweet_text],
            capture_output=True, text=True, timeout=30
        )
        if r.returncode == 0:
            tweet_id = r.stdout.strip()
            # Log to database
            log_twitter_post(client["id"], tweet_id, message, fb_post_id)
            print(f"[{client['name']}] Twitter: Cross-posted as tweet {tweet_id}")
            return True, tweet_id
        else:
            err = r.stderr.strip() or r.stdout.strip() or "Unknown error"
            print(f"[{client['name']}] Twitter: Post failed: {err}")
            return False, err
    except Exception as e:
        print(f"[{client['name']}] Twitter: Error: {e}")
        return False, str(e)


def cleanup_post_text(text, strip_emojis=True):
    """Clean text for image rendering — strip emojis and markdown formatting.
    Keeps the original text intact for Facebook captions (which support emojis)."""
    if not text:
        return ""
    result = text
    # Some sources (LLM output, JSON/API payloads, escaped templates) contain
    # literal "\n" / "\r\n" sequences instead of real control characters.
    # Facebook would print those as text, so normalise them to real line breaks.
    result = result.replace('\\r\\n', '\n').replace('\\n', '\n').replace('\\r', '\n')
    if strip_emojis:
        # Strip emoji characters
        emoji_pattern = _re_module.compile(
            "[\U0001F600-\U0001F64F"   # emoticons
            "\U0001F300-\U0001F5FF"   # symbols & pictographs
            "\U0001F680-\U0001F6FF"   # transport & map
            "\U0001F1E0-\U0001F1FF"   # flags
            "\U00002702-\U000027B0"   # dingbats
            "\U000024C2-\U0001F251"   # enclosed chars
            "\U0001F900-\U0001F9FF"   # supplemental symbols
            "\U0001FA00-\U0001FA6F"   # chess symbols
            "\U0001FA70-\U0001FAFF"   # symbols extended-A
            "\U00002600-\U000026FF"   # misc symbols
            "\U0000FE00-\U0000FE0F"   # variation selectors
            "\U0000200D"              # ZWJ
            "\U00002B50"              # star
            "\U00002757"              # exclamation
            "\U0000203C"              # double exclamation
            "\U00002049"              # exclamation question
            "\U000000A9"              # copyright
            "\U000000AE"              # registered
            "\U00002122"              # TM
            "\U00002934"              # arrow
            "\U00002935"              # arrow
            "]+", _re_module.UNICODE)
        result = emoji_pattern.sub('', result)
    # Strip markdown bold/italic markers (only ** and __ pairs)
    result = result.replace('**', '').replace('__', '')
    # Strip multiple spaces
    result = _re_module.sub(r'  +', ' ', result)
    # Strip leading/trailing whitespace
    result = result.strip()
    return result

# ---- AI Reply System ----
ZEN_URL = "https://opencode.ai/zen/v1/chat/completions"

def _get_zen_key():
    """Read OpenCode Zen API key from .env file."""
    search_paths = [
        os.path.join(BASE_DIR, ".env"),
        "/opt/data/.env",
        os.path.expanduser("~/.env"),
    ]
    for env_path in search_paths:
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    if line.strip().startswith("OPENCODE_ZEN_API_KEY="):
                        return line.strip().split("=", 1)[1].strip()
    return os.environ.get("OPENCODE_ZEN_API_KEY", "")

def is_spam_comment(text):
    """Basic spam filter to protect AI reply credits. Returns True if spam."""
    if not text or len(text.strip()) < 2:
        return True
    # All emoji (no real words)
    import re
    text_no_emoji = re.sub(r'[^\w\s]', '', text).strip()
    if len(text_no_emoji) < 3:
        return True
    # Just a URL
    if re.match(r'^https?://\S+$', text.strip()):
        return True
    # Excessive caps (shouting)
    if len(text) > 10 and sum(1 for c in text if c.isupper()) / len(text) > 0.8:
        return True
    # Common spam patterns
    spam_patterns = [
        r'click\s+here', r'free\s+money', r'earn\s+\$', r'bitcoin',
        r'crypto\s+giveaway', r'send\s+.*to\s+receive', r'double\s+your',
        r'whatsapp\s+.*message', r'forward\s+this', r'send\s+to\s+\d+',
        r'congratulations.*won', r'lottery', r'prince.*nigeria',
    ]
    text_lower = text.lower()
    if any(re.search(p, text_lower) for p in spam_patterns):
        return True
    return False

def get_ai_reply(commenter, comment_text, client_name, personality_desc, tone, post_message="", conversation="", client_id=None):
    """Generate an AI reply. Uses client's own provider if configured, falls back to global.
    Returns (reply_text, error)."""

    # Resolve API key and model: client-specific first, then global fallback
    api_key = None
    model = "big-pickle"
    base_url = ZEN_URL

    if client_id:
        from database import get_client, decrypt_key
        client = get_client(client_id)
        if client and client.get("ai_api_key"):
            decrypted = decrypt_key(client["ai_api_key"])
            if decrypted:
                api_key = decrypted
                if client.get("ai_model"):
                    model = client["ai_model"]
                if client.get("ai_base_url"):
                    base_url = client["ai_base_url"]

    # Fall back to global key
    if not api_key:
        api_key = _get_zen_key()
    if not api_key:
        return None, "No AI API key found (no client key and no global key)"

    # Build a concise prompt — keep it short to save tokens
    context = f"You are an AI assistant replying to Facebook comments on the page of {client_name}, a business"
    if personality_desc:
        context += f" with a {personality_desc} tone"
    context += "."

    if post_message:
        context += f"\n\nThe post they commented on said: \"{post_message[:200]}\""

    if conversation:
        context += f"\n\nConversation thread so far:\n{conversation}"

    context += "\n\nRules:\n"
    context += "- Reply in 1-3 sentences max\n"
    context += "- UK spelling, no dashes\n"
    context += "- Be helpful and natural, not salesy\n"
    context += "- Reply to the latest message in the thread\n"
    context += "- Don't repeat what you already said earlier in the conversation\n"
    context += "- If it's a general comment, acknowledge it and invite them to message for more\n"
    context += "- Don't make up specific services or prices\n"
    context += "- End with: [auto reply]"

    messages = [
        {"role": "system", "content": context},
        {"role": "user", "content": f"{commenter} commented: \"{comment_text}\"\n\nWrite a reply as the page."}
    ]

    try:
        resp = requests.post(
            base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json={
                "model": model,
                "messages": messages,
                "max_tokens": 150,
                "temperature": 0.7
            },
            timeout=30
        )
        data = resp.json()
        if "choices" in data and data["choices"]:
            reply = data["choices"][0]["message"]["content"].strip()
            return reply, None
        else:
            return None, f"Unexpected response: {data}"
    except Exception as e:
        return None, str(e)

def get_ai_daily_count(client_id):
    """Get number of AI replies used today for a client."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")
    c.execute("""
        SELECT COUNT(*) FROM ai_reply_log
        WHERE client_id = ? AND date(created_at) = ?
    """, (client_id, today))
    count = c.fetchone()[0]
    conn.close()
    return count

def log_ai_reply(client_id, comment_id, commenter):
    """Log an AI reply for tracking/rate limiting."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        INSERT INTO ai_reply_log (client_id, comment_id, commenter, created_at)
        VALUES (?, ?, ?, ?)
    """, (client_id, comment_id, commenter, datetime.now().isoformat()))
    conn.commit()
    conn.close()


def secure_facebook_request(method, url, params=None, data=None, timeout=30):
    """Make a secure HTTPS request to Facebook's API."""
    parsed = urlparse(url)
    if parsed.scheme != 'https':
        raise Exception(f"Insecure URL scheme: {parsed.scheme}. Only HTTPS is allowed.")
    if 'facebook.com' not in parsed.hostname:
        raise Exception(f"Non-Facebook hostname: {parsed.hostname}")

    session = requests.Session()
    session.verify = True
    headers = {
        'User-Agent': 'FB-Page-Manager/1.0',
        'Accept': 'application/json',
    }

    if method.upper() == 'GET':
        resp = session.get(url, params=params, headers=headers, timeout=timeout)
    elif method.upper() == 'POST':
        resp = session.post(url, params=params, data=data, headers=headers, timeout=timeout)
    else:
        raise Exception(f"Unsupported HTTP method: {method}")

    content_type = resp.headers.get('Content-Type', '')
    if 'application/json' not in content_type and 'text/javascript' not in content_type:
        raise Exception(f"Unexpected response content type: {content_type}")

    return resp


def get_client_content_pool(client_id, personality_id):
    """Get content for a client: client-specific pool first, then personality defaults."""
    # Check for client-specific content first
    client_pools = get_content_pools(client_id=client_id)
    if client_pools:
        return [dict(p) for p in client_pools]

    # Fall back to personality defaults
    if personality_id:
        return get_content_for_personality(personality_id)

    # Ultimate fallback
    return get_content_for_personality(2)  # Friendly & Casual


def calc_engagement_boost(client_id, min_posts=5):
    """Compare likes per content_type vs average to find what the audience likes best.

    Returns dict like {'tech_tip': 1.8, 'engagement': 1.0} — multipliers
    to apply to content selection weights. Only returns content_types that
    outperform the average by >15%.
    """
    from database import get_db
    db = get_db()
    rows = db.execute(
        "SELECT pm.likes, p.content_type FROM post_metrics pm "
        "JOIN posts p ON p.post_id = pm.post_id AND p.client_id = pm.client_id "
        "WHERE pm.client_id=? AND pm.likes > 0 AND p.content_type IS NOT NULL "
        "ORDER BY pm.id DESC LIMIT 30",
        (client_id,)
    ).fetchall()

    if len(rows) < min_posts:
        return {}

    # Group likes by content_type
    from collections import defaultdict
    type_likes = defaultdict(list)
    for likes, ctype in rows:
        type_likes[ctype].append(likes)

    all_likes = [likes for likes, _ in rows]
    avg_all = sum(all_likes) / len(all_likes)

    if avg_all == 0:
        return {}

    boost = {}
    for ctype, likes_list in type_likes.items():
        if len(likes_list) >= 2:
            avg_ct = sum(likes_list) / len(likes_list)
            ratio = avg_ct / avg_all
            if ratio > 1.15:  # >15% above average = worth boosting
                boost[ctype] = min(ratio * 1.5, 3.0)  # cap at 3x to avoid domination

    return boost


def pick_client_content(client_id, personality_id, recent_messages=None):
    """Select fresh client content or a weighted personality template.

    Returns None when every eligible candidate appears in recent history; this
    is the fail-closed signal that prevents a duplicate publication.
    """
    # Try client-specific pool first
    client_pools = get_content_pools(client_id=client_id)
    if client_pools and len(client_pools) >= 3:
        pool = [dict(p) for p in client_pools]
        pool = exclude_recent_content(pool, recent_messages)
        if not pool:
            return None

        # Weighted selection by content TYPE, respecting the personality's
        # time-of-day mix and engagement boost, instead of hard-prioritising
        # blog_article. Pick a type by weight, then a random item of that type,
        # so a single over-represented type can't drown the rest of the pool.
        boost = calc_engagement_boost(client_id)
        weights = get_content_weights(personality_id, engagement_boost=boost)
        weights.setdefault("blog_article", 15)  # curated links: present but minority
        present = {p.get("content_type", "general") for p in pool}
        type_weights = {t: w for t, w in weights.items() if t in present}
        for t in present:
            type_weights.setdefault(t, 10)
        if sum(type_weights.values()) <= 0:
            chosen = random.choice(pool)
        else:
            ctype = random.choices(list(type_weights), weights=list(type_weights.values()))[0]
            candidates = [p for p in pool if p.get("content_type", "general") == ctype]
            chosen = random.choice(candidates or pool)

        chosen["type"] = chosen.get("content_type", "general")
        return chosen

    # Use personality-weighted selection (generates varied content automatically)
    boost = calc_engagement_boost(client_id)
    if boost:
        print(f"  Engagement boost: {boost}")
    return pick_content_weighted(personality_id, recent_messages, boost)


def do_post(client_id, post_type="auto"):
    """Run one post attempt under an exclusive per-client process lock."""
    if isinstance(client_id, bool) or not isinstance(client_id, int) or client_id < 1:
        reason = "Invalid posting lock request: Client id must be a positive integer"
        log_post_attempt(client_id, post_type, "failure", reason)
        return None
    try:
        with client_post_lock(client_id) as acquired:
            if not acquired:
                reason = "Another post attempt for this client is already in progress"
                print(f"[Client {client_id}] {reason}; skipping")
                log_post_attempt(client_id, post_type, "skipped", reason)
                raise PostAlreadyInProgress(reason)
            return _do_post_locked(client_id, post_type)
    except PostLockUnavailable as error:
        reason = f"Secure posting lock unavailable: {error}"
        print(f"[Client {client_id}] {reason}; skipping")
        log_post_attempt(client_id, post_type, "failure", reason)
        raise


def do_video_post(client_id, dry_run=False):
    """Run the separate video publisher under the same per-client lock."""
    from video_gen import generate_video_for_client

    if dry_run:
        return generate_video_for_client(client_id, dry_run=True)
    if isinstance(client_id, bool) or not isinstance(client_id, int) or client_id < 1:
        return None, None, "Client id must be a positive integer"
    try:
        with client_post_lock(client_id) as acquired:
            if not acquired:
                reason = "Another post attempt for this client is already in progress"
                log_post_attempt(client_id, "video", "skipped", reason)
                raise PostAlreadyInProgress(reason)
            return generate_video_for_client(client_id, dry_run=False)
    except PostLockUnavailable as error:
        log_post_attempt(client_id, "video", "failure", f"Secure posting lock unavailable: {error}")
        raise


def _do_post_locked(client_id, post_type="auto"):
    """Post to Facebook while `do_post` holds the client's exclusive lock.

    Content selection and the recent-history check stay inside the lock so a
    second process cannot select the same candidate before the first is logged.
    `post_type` selects auto/image/video formatting for the existing publisher.
    """
    client = get_client(client_id)
    if not client:
        print(f"Client {client_id} not found")
        log_post_attempt(client_id, post_type, "failure", "Client not found")
        return None
    if not client["active"] or client["paused"]:
        reason = "paused" if client['paused'] else "inactive"
        print(f"Client {client_id} is {reason}")
        log_post_attempt(client_id, post_type, "failure", reason)
        return None

    personality_id = client.get("personality_id")
    page_id = client["page_id"]
    token = client["page_token"]

    # ---- Post type rotation ----
    if post_type == "auto":
        post_type = "image"
        print(f"[{client['name']}] Post type: image (video rotation disabled)")

    # For video posts, use the video generation pipeline instead of content pool
    if post_type == "video":
        try:
            from video_gen import generate_video_for_client
            video_path, video_id, err = generate_video_for_client(client_id)
            if err:
                print(f"[{client['name']}] Video post failed: {err} — falling back to image")
                post_type = "image"  # Fall through to image post
            elif video_id:
                print(f"[{client['name']}] Posted video: {video_id}")
                return video_id
            elif video_path:
                print(f"[{client['name']}] Video created (not uploaded): {video_path}")
                return video_path
            else:
                print(f"[{client['name']}] Video returned nothing — falling back to image")
                post_type = "image"
        except Exception as e:
            print(f"[{client['name']}] Video generation error: {e} — falling back to image")
            post_type = "image"

    # Keep a month of history at the configured three-posts/day cadence so the
    # finite built-in library cannot cycle back after only five days.
    recent = get_recent_posts(client_id, RECENT_POST_HISTORY_LIMIT)
    recent_msgs = [p["message"] for p in recent]

    # Safety check before posting — GLOBAL filter, applies to ALL clients and personalities
    # Try up to 5 content picks before giving up
    post_message = None
    chosen_content = None
    for attempt in range(5):
        content = pick_client_content(client_id, personality_id, recent_msgs)
        if content is None:
            print(f"[{client['name']}] No unused content remains in the recent-history window; skipping post")
            log_post_attempt(client_id, post_type, "skipped", "No fresh content in recent-history window")
            return None
        candidate = content["message"]
        if content.get("hashtags"):
            candidate += f"\n\n{content['hashtags']}"
        is_safe, safety_reason = check_content_safety(candidate)
        if is_safe:
            post_message = candidate
            chosen_content = content
            break
        print(f"[{client['name']}] Attempt {attempt+1} BLOCKED by global safety filter: {safety_reason}")
        # Add blocked message to recent list so we don't pick it again
        recent_msgs = recent_msgs + [content["message"]]

    if post_message is None:
        print(f"[{client['name']}] ALL 5 ATTEMPTS BLOCKED by global safety filter. Skipping post.")
        log_post_attempt(client_id, post_type, "failure", "All 5 content attempts blocked by global safety filter")
        return None

    # Blog articles: tell people the article link is in the comments
    # ONLY append the note when there's an actual link_comment to post —
    # otherwise the caption promises a link that never appears (silent
    # failure when the pipeline inserted the item with an empty link_comment).
    if (chosen_content.get("type") == "blog_article" or chosen_content.get("content_type") == "blog_article") and chosen_content.get("link_comment"):
        post_message += "\n\n🔗 Full article link in the comments 👇"

    # Strip markdown formatting (**bold**, __italic__) from the Facebook caption
    # Facebook doesn't render markdown — it shows as literal ** characters
    post_message = cleanup_post_text(post_message, strip_emojis=False)

    # ---- Text-only posts (organic look, no branded image) ----
    if chosen_content.get("type") == "text" or chosen_content.get("content_type") == "text":
        try:
            resp = requests.post(
                f"{GRAPH_URL}/{page_id}/feed",
                params={"access_token": token, "message": post_message},
                timeout=30
            )
            result = resp.json()
            if "id" in result:
                post_id = result["id"]
                log_post(client_id, post_id, chosen_content["message"], "text", post_type="text")
                print(f"[{client['name']}] Posted text: {post_id}")
                record_post_metrics(client_id, post_id, 0, 0, 0, 0, 0)
                _crosspost_to_twitter(client, post_message, post_id)
                return post_id
            else:
                print(f"[{client['name']}] Text post failed: {result.get('error', {}).get('message', result)[:200]}")
                return None
        except Exception as e:
            print(f"[{client['name']}] Text post error: {e}")
            return None

    # ---- Pre-existing video content from pool ----
    if chosen_content.get("type") == "video" or chosen_content.get("content_type") == "video":
        video_path = chosen_content.get("video_path", "")
        if video_path and os.path.exists(video_path):
            try:
                from video_gen import upload_facebook_video
                video_id, err = upload_facebook_video(
                    page_id, token, video_path,
                    title=f"{client['name']}",
                    description=post_message,
                )
                if err:
                    print(f"[{client['name']}] Video upload failed: {err}")
                    return None
                log_post(client_id, video_id, post_message, "video", post_type="video")
                print(f"[{client['name']}] Posted video: {video_id}")
                record_post_metrics(client_id, video_id, 0, 0, 0, 0, 0)
                return video_id
            except Exception as e:
                print(f"[{client['name']}] Video upload error: {e}")
                return None
        else:
            print(f"[{client['name']}] Video content selected but no video file found: {video_path}")
            return None

    # ---- IMAGE + TEXT CONTENT ----
    # Generate branded image
    image_path = None
    brand_style = client.get("brand_style") or {}

    if post_type == "video":
        logged_post_type = "video"
    else:
        logged_post_type = "image"

    if not image_path and brand_style and brand_style.get("colours"):
        try:
            from image_gen import generate_post_image

            # Extract product data for product posts
            product_image_url = chosen_content.get("product_image", "") if chosen_content.get("type") == "product" else None
            product_price = None

            image_path = generate_post_image(
                client_name=client["name"],
                message=cleanup_post_text(chosen_content["message"]),
                brand_style=brand_style,
                content_type=chosen_content.get("type", "general"),
                website=client.get("website", ""),
                page_id=client.get("page_id"),
                page_token=client.get("page_token"),
                product_image_url=product_image_url,
                product_price=product_price,
            )
            if image_path:
                print(f"[{client['name']}] Generated image: {image_path}")
        except Exception as e:
            print(f"[{client['name']}] Image generation failed: {e}")
            image_path = None

    post_id = None
    try:
        # If we have an image, use the /photos endpoint (image + message together)
        if image_path and os.path.exists(image_path):
            post_id = upload_facebook_photo(page_id, token, image_path, post_message)
            if post_id:
                log_post(client_id, post_id, chosen_content["message"], chosen_content.get("type", "general"), post_type=logged_post_type)
                print(f"[{client['name']}] Posted with image ({logged_post_type}, {chosen_content.get('type', 'general')}): {post_id}")

                # If there's a link, post it as the FIRST COMMENT
                comment_added = False
                if chosen_content.get("link_comment"):
                    time_module.sleep(2)
                    comment_token = token
                    # Retry up to 3 times on timeout
                    for attempt in range(3):
                        try:
                            comment_resp = secure_facebook_request(
                                'POST',
                                f"{GRAPH_URL}/{post_id}/comments",
                                params={"access_token": comment_token, "message": chosen_content["link_comment"]},
                                timeout=30
                            )
                            comment_result = comment_resp.json()
                            if "id" in comment_result:
                                print(f"[{client['name']}] Added link in first comment")
                                comment_added = True
                                break
                            else:
                                err = comment_result.get("error", {}).get("message", "Unknown")[:80]
                                print(f"[{client['name']}] Comment failed (link not added): {err}")
                                break
                        except Exception as e:
                            if "timed out" in str(e).lower() and attempt < 2:
                                print(f"[{client['name']}] Comment timeout, retrying ({attempt+1}/3)...")
                                time_module.sleep(3)
                            else:
                                print(f"[{client['name']}] Comment error: {e}")
                                break

                record_post_metrics(client_id, post_id, 0, 0, 0, 0, 0)
                _crosspost_to_twitter(client, post_message, post_id)
                if chosen_content.get("link_comment") and not comment_added:
                    log_post_attempt(client_id, post_type, "success", "Posted with image; LINK COMMENT MISSING (caption promised link in comments)", post_id=post_id)
                else:
                    log_post_attempt(client_id, post_type, "success", "Posted with image", post_id=post_id)

                # Disable pool item so it can't be posted again
                pool_id = chosen_content.get("id")
                if pool_id:
                    db = get_db()
                    db.execute("UPDATE content_pools SET enabled = 0 WHERE id = ?", (pool_id,))
                    db.commit()
                    db.close()
                    print(f"[{client['name']}] Disabled pool item #{pool_id} (already posted)")

                return post_id
            else:
                print(f"[{client['name']}] Photo post failed, falling back to text-only")
                log_post_attempt(client_id, post_type, "failure", "Photo upload failed, text fallback")
                # Fall through to text-only post
        if not post_id:
            # Text-only post — used when no image OR photo upload failed
            resp = secure_facebook_request(
                'POST',
                f"{GRAPH_URL}/{page_id}/feed",
                params={"access_token": token, "message": post_message}
            )
            result = resp.json()
            if "id" in result:
                post_id = result["id"]
                log_post(client_id, post_id, chosen_content["message"], chosen_content.get("type", "general"), post_type=logged_post_type)
                print(f"[{client['name']}] Posted text-only ({logged_post_type}, {chosen_content.get('type', 'general')}): {post_id}")
                record_post_metrics(client_id, post_id, 0, 0, 0, 0, 0)

                comment_added = False
                if chosen_content and chosen_content.get("link_comment"):
                    time_module.sleep(2)
                    comment_token = token
                    # Retry up to 3 times on timeout
                    for attempt in range(3):
                        try:
                            comment_resp = secure_facebook_request(
                                'POST',
                                f"{GRAPH_URL}/{post_id}/comments",
                                params={"access_token": comment_token, "message": chosen_content["link_comment"]},
                                timeout=30
                            )
                            comment_result = comment_resp.json()
                            if "id" in comment_result:
                                print(f"[{client['name']}] Added link in first comment")
                                comment_added = True
                                break
                            else:
                                err = comment_result.get("error", {}).get("message", "Unknown")[:80]
                                print(f"[{client['name']}] Comment failed (link not added): {err}")
                                break
                        except Exception as e:
                            if "timed out" in str(e).lower() and attempt < 2:
                                print(f"[{client['name']}] Comment timeout, retrying ({attempt+1}/3)...")
                                time_module.sleep(3)
                            else:
                                print(f"[{client['name']}] Comment error: {e}")
                                break

                _crosspost_to_twitter(client, post_message, post_id)
                if chosen_content and chosen_content.get("link_comment") and not comment_added:
                    log_post_attempt(client_id, post_type, "success", "Text-only fallback; LINK COMMENT MISSING (caption promised link in comments)", post_id=post_id)
                else:
                    log_post_attempt(client_id, post_type, "success", "Text-only fallback", post_id=post_id)
                return post_id
            else:
                print(f"[{client['name']}] Post failed: {result}")
                log_post_attempt(client_id, post_type, "failure", f"Post API error: {result[:200] if isinstance(result, str) else result.get('error', {}).get('message', 'unknown')[:200]}")
                return None
    except Exception as e:
        print(f"[{client['name']}] Error: {e}")
        log_post_attempt(client_id, post_type, "failure", f"Exception: {e}")
        return None


def upload_facebook_photo(page_id, token, image_path, message):
    """Upload a photo to Facebook page with a message. Returns post_id or None."""
    import requests

    url = f"{GRAPH_URL}/{page_id}/photos"
    params = {"access_token": token, "message": message, "published": "true"}

    with open(image_path, "rb") as img_file:
        files = {"source": ("image.png", img_file, "image/png")}
        resp = requests.post(url, params=params, files=files, timeout=30, verify=True)

    if resp.status_code == 200:
        result = resp.json()
        return result.get("id") or result.get("post_id")
    else:
        print(f"  Photo upload HTTP {resp.status_code}: {resp.text[:200]}")
        return None


def do_check_replies(client_id):
    """Check and reply to comments — personality-aware replies."""
    client = get_client(client_id)
    if not client or not client["active"]:
        return 0

    token = client["page_token"]
    page_id = client["page_id"]
    personality_id = client.get("personality_id", 2)
    reply_count = 0

    # Get personality tone for reply style
    personality = get_personality(personality_id) if personality_id else None
    tone = personality.get("tone", "friendly") if personality else "friendly"

    # Contextual reply engine — pattern matched but natural
    def make_reply(commenter, text):
        """Generate a contextual reply matched to personality and comment content."""
        text_lower = text.lower()
        has_question = "?" in text

        # --- Price / cost / quote enquiries ---
        if any(w in text_lower for w in ["price", "cost", "how much", "quote", "pricing", "charge", "rates", "fee"]):
            if "professional" in tone:
                return f"Hi {commenter}! It really depends on the specifics. Drop us a message and we'll put together a proper quote — no obligation. What kind of project are you looking at?"
            elif "bold" in tone:
                return f"Hi {commenter}! Depends on what you need. DM us the details and we'll give you a straight answer on pricing."
            elif "luxury" in tone:
                return f"Hello {commenter}! We'd be happy to discuss options with you. Do drop us a message and we can arrange a time to chat properly."
            elif "creative" in tone:
                return f"Hey {commenter}! Every project's a bit different. Drop us a message and we'll figure out what works for you."
            else:
                return f"Hi {commenter}! It depends on what you need. Drop us a message and we'll give you a proper quote, no obligation. What kind of thing are you after?"

        # --- Website build / design / redesign ---
        if any(w in text_lower for w in ["website", "web site", "build", "create", "design", "redesign", "rebuild", "make a site", "new site", "new website"]):
            if "professional" in tone:
                return f"Hi {commenter}! We'd be happy to help. What kind of project are you considering? Drop us a message and we can talk through the options."
            elif "bold" in tone:
                return f"Hi {commenter}! We can definitely help with that. DM us the details and let's get it sorted."
            elif "luxury" in tone:
                return f"Hello {commenter}! We'd love to hear more about what you have in mind. Do get in touch when you have a moment."
            elif "creative" in tone:
                return f"Hey {commenter}! That sounds interesting. What kind of vibe are you going for? Drop us a message."
            else:
                return f"Hi {commenter}! We'd love to help with that. What kind of business is it for? Drop us a message and we can figure out the best approach."

        # --- Hosting / domain / server ---
        if any(w in text_lower for w in ["host", "server", "hosting", "domain", "dns", "nameserver", "transfer domain", "move hosting"]):
            if "professional" in tone:
                return f"Hi {commenter}! We offer reliable hosting with proper support. What are you currently using? We can probably help."
            else:
                return f"Hi {commenter}! We can help with that. What are you currently on? Drop us a message and we'll see what we can do."

        # --- SSL / security ---
        if any(w in text_lower for w in ["ssl", "security", "secure", "https", "certificate", "hack", "hacked", "malware", "virus"]):
            return f"Hi {commenter}! Security is really important. If you're having issues or want to check your setup, drop us a message and we'll take a look."

        # --- SEO / Google ranking ---
        if any(w in text_lower for w in ["seo", "google ranking", "search ranking", "page one", "first page", "search results", "visibility"]):
            return f"Hi {commenter}! SEO can make a big difference. It's a bit of a minefield though — drop us a message and we can give you an honest assessment of where you stand."

        # --- Speed / performance ---
        if any(w in text_lower for w in ["slow", "speed", "performance", "loading", "fast", "optimise", "optimize", "page speed", "core web vitals"]):
            return f"Hi {commenter}! Speed is one of those things that affects everything — rankings, conversions, user experience. If you want us to take a look, drop us a message."

        # --- Mobile / responsive ---
        if any(w in text_lower for w in ["mobile", "responsive", "phone", "iphone", "android", "tablet", "ipad"]):
            return f"Hi {commenter}! Mobile experience is huge these days — most visitors are on their phones. If something's not looking right on mobile, let us know and we can help."

        # --- WordPress ---
        if any(w in text_lower for w in ["wordpress", "wp", "plugin", "theme", "elementor", "divi"]):
            return f"Hi {commenter}! We work with WordPress a lot. If you're having trouble or want to improve things, drop us a message."

        # --- E-commerce / shop / online store ---
        if any(w in text_lower for w in ["shop", "ecommerce", "e-commerce", "online store", "sell online", "payment", "checkout", "cart", "woocommerce"]):
            return f"Hi {commenter}! Setting up an online shop properly makes all the difference. If you want to chat through what you need, drop us a message."

        # --- Thanks / appreciation ---
        if any(w in text_lower for w in ["thanks", "thank you", "cheers", "helpful", "great post", "good tip", "love this", "brilliant", "awesome"]):
            if "luxury" in tone:
                return f"Thank you {commenter}! We're so glad you found it valuable. Do let us know if there's anything else we can help with."
            elif "creative" in tone:
                return f"Cheers {commenter}! Glad it resonated. What are you working on at the moment?"
            else:
                return f"Cheers {commenter}! Glad it was helpful. Is there anything specific you're working on at the moment?"

        # --- Recommendations / referrals ---
        if any(w in text_lower for w in ["recommend", "referral", "know someone", "looking for", "need a", "anyone who"]):
            return f"Hi {commenter}! We might be able to help with that, or point you in the right direction. Drop us a message with some details."

        # --- Complaints / negative feedback ---
        if any(w in text_lower for w in ["disappointed", "terrible", "awful", "worst", "scam", "rip off", "ripoff", "complaint", "unhappy", "frustrated", "angry", "rubbish", "useless"]):
            return f"Hi {commenter}! Sorry to hear you've had a bad experience. We'd like to make it right — drop us a message with some details and we'll look into it."

        # --- General questions (catch-all for "?") ---
        if has_question:
            if "professional" in tone:
                return f"Hi {commenter}! Good question — this is an automated reply. Drop us a message and we'll give you a proper answer."
            elif "bold" in tone:
                return f"Hi {commenter}! Good one — auto reply here. DM us and we'll sort you out."
            elif "luxury" in tone:
                return f"Hello {commenter}! We'd be happy to help — this is an automated response. Do get in touch when you have a moment."
            elif "creative" in tone:
                return f"Hey {commenter}! Interesting question — this is an auto reply. Drop us a message and we'll see what we can do."
            else:
                return f"Hi {commenter}! Good question — this is an automated reply. Drop us a message and we'll help you out."

        # --- General interest / info ---
        if any(w in text_lower for w in ["interested", "info", "information", "more details", "tell me more", "learn more", "find out"]):
            return f"Hi {commenter}! Happy to help — what specifically are you looking for? Drop us a message."

        # --- Poll answers (numbers) ---
        if any(w in text_lower for w in ["1", "one", "first"]):
            return f"👍 Good choice {commenter}! A lot of people overlook that one. Have you thought about what you'd want?"
        if any(w in text_lower for w in ["2", "two", "second"]):
            return f"Solid choice {commenter}! That's a common one. Would you like some tips on sorting that out?"
        if any(w in text_lower for w in ["3", "three", "third"]):
            return f"Yeah that's a big one {commenter}! It's fixable though. What kind of setup have you got at the moment?"
        if any(w in text_lower for w in ["4", "four", "fourth"]):
            return f"No worries {commenter}! Everyone starts somewhere. What kind of thing are you thinking about?"

        # --- Default: acknowledge what they said + engage ---
        snippet = text[:60].strip()
        if len(text) > 60:
            snippet += "..."
        if "luxury" in tone:
            return f"Thank you {commenter}! We appreciate you taking the time. Regarding \"{snippet}\" — is there anything specific we can help you with?"
        elif "bold" in tone:
            return f"Cheers {commenter}! Let us know if you need anything. [auto reply]"
        elif "creative" in tone:
            return f"Hey {commenter}! Thanks for stopping by — this is an auto reply. What's on your mind?"
        else:
            return f"Hi {commenter}! Thanks for the comment — this is an automated reply. Drop us a message and a real person will get back to you!"

    try:
        resp = secure_facebook_request(
            'GET',
            f"{GRAPH_URL}/{page_id}/feed",
            params={"access_token": token, "limit": 10, "fields": "id,message"}
        )
        posts = resp.json().get("data", [])

        # Build a map of post_id -> post_message for AI context
        post_messages = {p["id"]: p.get("message", "") for p in posts}

        # Track which comment threads we've already replied to
        replied_threads = set()
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute("SELECT comment_id FROM replies WHERE client_id = ?", (client_id,)).fetchall()
        already_replied = {r[0] for r in rows}
        conn.close()

        for post in posts:
            # Fetch top-level comments with their nested replies
            resp2 = secure_facebook_request(
                'GET',
                f"{GRAPH_URL}/{post['id']}/comments",
                params={
                    "access_token": token,
                    "limit": 25,
                    "fields": "id,message,from,comments.limit(20){id,message,from}"
                }
            )
            comments = resp2.json().get("data", [])

            for comment in comments:
                comment_id = comment.get("id", "")
                comment_from_id = comment.get("from", {}).get("id", "")

                # Build the full thread: top-level comment + all replies
                thread = []
                thread.append({
                    "id": comment_id,
                    "message": comment.get("message", ""),
                    "from_name": comment.get("from", {}).get("name", "there"),
                    "from_id": comment_from_id,
                    "is_page": comment_from_id == page_id
                })

                # Add nested replies to the thread
                nested = comment.get("comments", {}).get("data", [])
                for reply in nested:
                    reply_id = reply.get("id", "")
                    reply_from_id = reply.get("from", {}).get("id", "")
                    thread.append({
                        "id": reply_id,
                        "message": reply.get("message", ""),
                        "from_name": reply.get("from", {}).get("name", "there"),
                        "from_id": reply_from_id,
                        "is_page": reply_from_id == page_id
                    })

                # Find the latest human (non-page) comment in the thread
                latest_human = None
                for t in reversed(thread):
                    if not t["is_page"]:
                        latest_human = t
                        break

                # Skip if all comments are from the page itself
                if not latest_human:
                    continue

                # Skip if the latest comment is already from the page (we replied last)
                # Find the last comment in the thread
                last_comment = thread[-1]
                if last_comment["is_page"]:
                    continue

                # Skip if we've already replied to this specific comment
                target_id = latest_human["id"]
                if target_id in already_replied:
                    continue

                # Skip if target is a top-level comment we replied to (thread already handled)
                if comment_id in already_replied and latest_human["id"] == comment_id:
                    continue

                commenter = latest_human["from_name"]
                text = latest_human["message"]

                # Spam check on the target comment
                if is_spam_comment(text):
                    continue

                # Build conversation context for AI from the thread
                conversation_lines = []
                for t in thread:
                    speaker = "Page" if t["is_page"] else t["from_name"]
                    conversation_lines.append(f"{speaker}: {t['message']}")
                conversation_context = "\n".join(conversation_lines)

                # --- AI reply mode ---
                use_ai = client.get("ai_replies_enabled", 0)
                ai_limit = client.get("ai_daily_limit", 20)
                ai_used = get_ai_daily_count(client_id) if use_ai else ai_limit

                if use_ai and ai_used < ai_limit:
                    personality_obj = get_personality(personality_id) if personality_id else None
                    p_desc = personality_obj.get("description", "") if personality_obj else ""
                    p_tone = personality_obj.get("tone", "friendly") if personality_obj else "friendly"
                    post_msg = post_messages.get(post.get("id", ""), "")

                    ai_reply, ai_error = get_ai_reply(
                        commenter, text, client["name"], p_desc, p_tone, post_msg,
                        conversation=conversation_context, client_id=client["id"]
                    )
                    if ai_reply:
                        reply_text = ai_reply
                        log_ai_reply(client_id, target_id, commenter)
                    elif ai_error:
                        print(f"[{client['name']}] AI reply failed: {ai_error}, using template")
                        reply_text = make_reply(commenter, text)
                    else:
                        reply_text = make_reply(commenter, text)
                else:
                    if use_ai and ai_used >= ai_limit:
                        print(f"[{client['name']}] AI daily limit reached ({ai_used}/{ai_limit}), using template")
                    reply_text = make_reply(commenter, text)

                # Safety check
                is_safe, safety_reason = check_content_safety(reply_text)
                if not is_safe:
                    reply_text = f"Hi {commenter}! Thanks for the comment. Drop us a message and we'll help you out."

                # Reply to the LATEST human comment, not the top-level one
                secure_facebook_request(
                    'POST',
                    f"{GRAPH_URL}/{target_id}/comments",
                    params={"access_token": token, "message": reply_text}
                )

                # Log that we replied to this comment
                conn = sqlite3.connect(DB_PATH)
                conn.execute(
                    "INSERT INTO replies (client_id, post_id, comment_id, commenter, comment_text, reply_text, replied_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (client_id, post["id"], target_id, commenter, text, reply_text, datetime.now().isoformat())
                )
                conn.commit()
                conn.close()

                reply_count += 1
                time_module.sleep(1)

        if reply_count:
            print(f"[{client['name']}] Replied to {reply_count} comments")
    except Exception as e:
        print(f"[{client['name']}] Reply error: {e}")

    return reply_count


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 run_client.py <client_id> <post|check_replies|video_post> [--ascii] [--image] [--video]")
        sys.exit(1)

    cid = int(sys.argv[1])
    cmd = sys.argv[2]

    if cmd == "post":
        # Determine post type from flags
        if "--ascii" in sys.argv:
            post_type = "ascii"
        elif "--image" in sys.argv:
            post_type = "image"
        elif "--video" in sys.argv:
            post_type = "video"
        else:
            post_type = "auto"  # rotate by default
        try:
            result = do_post(cid, post_type=post_type)
        except (PostAlreadyInProgress, PostLockUnavailable):
            sys.exit(2)
        sys.exit(0 if result else 1)
    elif cmd == "check_replies":
        do_check_replies(cid)
    elif cmd == "video_post":
        try:
            video_path, video_id, err = do_video_post(cid)
        except (PostAlreadyInProgress, PostLockUnavailable):
            sys.exit(2)
        if err:
            print(f"Video post failed: {err}")
            sys.exit(1)
        if video_id:
            print(f"Video posted: {video_id}")
        elif video_path:
            print(f"Video created (not uploaded): {video_path}")
        sys.exit(0)
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
