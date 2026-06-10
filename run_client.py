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

# Import personality engine
sys.path.insert(0, BASE_DIR)
from personality import (
    pick_content_weighted, check_content_safety, get_content_for_personality,
    get_content_weights, get_time_slot
)
from database import get_client, get_recent_posts, log_post, get_content_pools, get_personality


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


def pick_client_content(client_id, personality_id, recent_messages=None):
    """Pick content for a client using their pool or personality defaults."""
    # Try client-specific pool first
    client_pools = get_content_pools(client_id=client_id)
    if client_pools:
        pool = [dict(p) for p in client_pools]
        if recent_messages:
            available = [p for p in pool if p.get("message", "") not in recent_messages]
            if available:
                pool = available
        chosen = random.choice(pool)
        chosen["type"] = chosen.get("content_type", "general")
        return chosen

    # Use personality-weighted selection
    return pick_content_weighted(personality_id, recent_messages)


def do_post(client_id):
    """Post to a client's Facebook page using personality-matched content."""
    client = get_client(client_id)
    if not client:
        print(f"Client {client_id} not found")
        return None
    if not client["active"] or client["paused"]:
        print(f"Client {client_id} is {'paused' if client['paused'] else 'inactive'}")
        return None

    personality_id = client.get("personality_id")
    page_id = client["page_id"]
    token = client["page_token"]

    # Get recent posts to avoid repeats
    recent = get_recent_posts(client_id, 15)
    recent_msgs = [p["message"] for p in recent]

    # Pick content
    content = pick_client_content(client_id, personality_id, recent_msgs)

    # Build post message
    post_message = content["message"]
    if content.get("hashtags"):
        post_message += f"\n\n{content['hashtags']}"

    # Safety check before posting
    is_safe, safety_reason = check_content_safety(post_message)
    if not is_safe:
        print(f"[{client['name']}] BLOCKED by safety filter: {safety_reason}")
        # Try once more with different content
        content = pick_client_content(client_id, personality_id, recent_msgs + [content["message"]])
        post_message = content["message"]
        if content.get("hashtags"):
            post_message += f"\n\n{content['hashtags']}"
        is_safe, safety_reason = check_content_safety(post_message)
        if not is_safe:
            print(f"[{client['name']}] Second attempt also BLOCKED: {safety_reason}. Skipping post.")
            return None

    try:
        resp = secure_facebook_request(
            'POST',
            f"{GRAPH_URL}/{page_id}/feed",
            params={"access_token": token, "message": post_message}
        )
        result = resp.json()
        if "id" in result:
            post_id = result["id"]
            log_post(client_id, post_id, content["message"], content.get("type", "general"))
            print(f"[{client['name']}] Posted ({content.get('type', 'general')}): {post_id}")

            # If there's a link, post it as the FIRST COMMENT
            if content.get("link_comment"):
                time_module.sleep(2)
                secure_facebook_request(
                    'POST',
                    f"{GRAPH_URL}/{post_id}/comments",
                    params={"access_token": token, "message": content["link_comment"]}
                )
                print(f"[{client['name']}] Added link in first comment")

            return post_id
        else:
            print(f"[{client['name']}] Post failed: {result}")
            return None
    except Exception as e:
        print(f"[{client['name']}] Error: {e}")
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

    # Reply templates matched to personality tone
    def make_reply(commenter, text):
        """Generate a contextual reply matched to personality."""
        text_lower = text.lower()

        # Price/cost enquiries
        if any(w in text_lower for w in ["price", "cost", "how much", "quote", "pricing"]):
            if "professional" in tone:
                return f"Hi {commenter}! It depends on the specifics. Drop us a message and we'll put together a proper quote — no obligation. What are you looking for?"
            elif "bold" in tone:
                return f"Hi {commenter}! Depends on what you need. DM us the details and we'll give you a straight answer on pricing."
            elif "luxury" in tone:
                return f"Hello {commenter}! We'd be happy to discuss options with you. Do drop us a message and we can arrange a time to chat properly."
            elif "creative" in tone:
                return f"Hey {commenter}! Every project's a bit different. Drop us a message and we'll figure out what works for you."
            else:
                return f"Hi {commenter}! It really depends on what you need. Drop us a message and we'll give you a proper quote, no obligation. What kind of thing are you after?"

        # Service enquiries
        if any(w in text_lower for w in ["website", "build", "create", "design", "redesign", "make"]):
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

        # Hosting/domain
        if any(w in text_lower for w in ["host", "server", "hosting", "domain"]):
            if "professional" in tone:
                return f"Hi {commenter}! We offer reliable hosting with proper support. What are you currently using? We can probably help."
            else:
                return f"Hi {commenter}! We can help with that. What are you currently on? Drop us a message and we'll see what we can do."

        # Thanks/appreciation
        if any(w in text_lower for w in ["thanks", "thank you", "cheers", "helpful", "great post", "good tip"]):
            if "luxury" in tone:
                return f"Thank you {commenter}! We're so glad you found it valuable. Do let us know if there's anything else we can help with."
            elif "creative" in tone:
                return f"Cheers {commenter}! Glad it resonated. What are you working on at the moment?"
            else:
                return f"Cheers {commenter}! Glad it was helpful. Is there anything specific you're working on at the moment?"

        # General interest
        if any(w in text_lower for w in ["interested", "info", "information", "more details", "tell me more"]):
            return f"Hi {commenter}! Happy to help — what specifically are you looking for? Drop us a message."

        # Poll answers (numbers)
        if any(w in text_lower for w in ["1", "one", "first"]):
            return f"👍 Good choice {commenter}! A lot of people overlook that one. Have you thought about what you'd want?"
        if any(w in text_lower for w in ["2", "two", "second"]):
            return f"Solid choice {commenter}! That's a common one. Would you like some tips on sorting that out?"
        if any(w in text_lower for w in ["3", "three", "third"]):
            return f"Yeah that's a big one {commenter}! It's fixable though. What kind of setup have you got at the moment?"
        if any(w in text_lower for w in ["4", "four", "fourth"]):
            return f"No worries {commenter}! Everyone starts somewhere. What kind of thing are you thinking about?"

        # Default
        if "luxury" in tone:
            return f"Thank you {commenter}! We appreciate you taking the time. Is there anything we can help you with?"
        elif "bold" in tone:
            return f"Cheers {commenter}! Let us know if you need anything."
        elif "creative" in tone:
            return f"Hey {commenter}! Thanks for stopping by. What's on your mind?"
        else:
            return f"Hi {commenter}! Thanks for the comment. What's your biggest challenge at the moment?"

    try:
        resp = secure_facebook_request(
            'GET',
            f"{GRAPH_URL}/{page_id}/feed",
            params={"access_token": token, "limit": 10, "fields": "id,message"}
        )
        posts = resp.json().get("data", [])

        for post in posts:
            resp2 = secure_facebook_request(
                'GET',
                f"{GRAPH_URL}/{post['id']}/comments",
                params={"access_token": token, "limit": 50, "fields": "id,message,from"}
            )
            comments = resp2.json().get("data", [])

            for comment in comments:
                if comment.get("from", {}).get("id") == page_id:
                    continue
                commenter = comment.get("from", {}).get("name", "there")
                text = comment.get("message", "")

                reply = make_reply(commenter, text)

                # Safety check reply
                is_safe, safety_reason = check_content_safety(reply)
                if not is_safe:
                    reply = f"Hi {commenter}! Thanks for the comment. Drop us a message and we'll help you out."

                secure_facebook_request(
                    'POST',
                    f"{GRAPH_URL}/{comment['id']}/comments",
                    params={"access_token": token, "message": reply}
                )
                reply_count += 1
                time_module.sleep(1)

        if reply_count:
            print(f"[{client['name']}] Replied to {reply_count} comments")
    except Exception as e:
        print(f"[{client['name']}] Reply error: {e}")

    return reply_count


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 run_client.py <client_id> <post|check_replies>")
        sys.exit(1)

    cid = int(sys.argv[1])
    cmd = sys.argv[2]

    if cmd == "post":
        result = do_post(cid)
        sys.exit(0 if result else 1)
    elif cmd == "check_replies":
        do_check_replies(cid)
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
